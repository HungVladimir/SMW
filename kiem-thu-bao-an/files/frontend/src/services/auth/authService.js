import { localizedError, t } from "@/i18n/index.js";
import {
  fetchPublicSites,
  requestSingleId,
  requestSiteChange,
} from "./singleIdApi.js";
import { getSdkAuthenticationGate } from "./sdkAuthenticationGate.js";
import {
  extractProfileEmail,
  mapUserProfile,
} from "../../utils/userProfile.js";
import { resolveExtensionDigits } from "../../utils/directorySearch.js";
import {
  captureSessionContext,
  assertSessionContext,
  isSessionContextCurrent,
  createSessionFetch,
  invalidateSession,
} from "./sessionScope.js";
import { callState } from "../../state/callState.js";
import { userSessionState } from "../../state/sessionState.js";
import { clearFailedAvatars } from "../../state/avatarState.js";
import { logger } from "../common/loggerService.js";

const DEFAULT_WAZO_HOST = "107.126.11.126:9443";
const SESSION_HEALTH_POLL_INTERVAL_MS = 30000;
const CLIENT_INCIDENT_CODES = new Set([
  "MICROPHONE_MISSING",
  "MICROPHONE_PERMISSION",
  "MICROPHONE_UNAVAILABLE",
  "MICROPHONE_UNSUPPORTED",
  "SPEAKER_UNAVAILABLE",
  "SPEAKER_PERMISSION",
  "SPEAKER_UNSUPPORTED",
  "CERTIFICATE_UNTRUSTED",
  "WEBRTC_CONNECTION_FAILED",
  "WEBRTC_AUDIO_FAILED",
]);

const SESSION_STORAGE_KEYS = {
  clientId: "smartcall_client_id",
  token: "smartcall_wazo_token",
  refreshToken: "smartcall_wazo_refreshToken",
  host: "smartcall_wazo_host",
  sessionUuid: "smartcall_session_uuid",
  userUuid: "smartcall_user_uuid",
  extension: "smartcall_extension",
  username: "smartcall_username",
  department: "smartcall_department",
  loggedIn: "smartcall_logged_in",
  siteKey: "smartcall_site_key",
  siteLabel: "smartcall_site_label",
  extensionDigits: "smartcall_extension_digits",
  selectedSite: "smartcall_selected_site",
};

const TAB_STORAGE_KEYS = {
  sessionId: "smartcall_session_id",
};

// Danh sách khóa phiên cần xóa khi đăng xuất; giữ smartcall_wazo_host và smartcall_selected_site
// để nhớ lựa chọn tổng đài gần nhất, đồng thời dọn các khóa danh tính cũ nếu còn sót.
const CLEARABLE_SESSION_KEYS = [
  SESSION_STORAGE_KEYS.clientId,
  SESSION_STORAGE_KEYS.token,
  SESSION_STORAGE_KEYS.refreshToken,
  SESSION_STORAGE_KEYS.sessionUuid,
  SESSION_STORAGE_KEYS.userUuid,
  SESSION_STORAGE_KEYS.extension,
  SESSION_STORAGE_KEYS.username,
  SESSION_STORAGE_KEYS.department,
  SESSION_STORAGE_KEYS.loggedIn,
  SESSION_STORAGE_KEYS.siteKey,
  SESSION_STORAGE_KEYS.siteLabel,
  SESSION_STORAGE_KEYS.extensionDigits,
  "smartcall_login_username",
  "smartcall_user_exten",
  "smartcall_user_department",
  "smartcall_sip_user",
];

/** Kiểm tra một phần tử session từ Wazo Auth có thuộc thiết bị/tab khác với phiên hiện tại hay không. */
function isOtherDeviceSession(sessionItem, currentSessionUuid) {
  return Boolean(sessionItem?.uuid && sessionItem.uuid !== currentSessionUuid);
}

/** Tạo mã phiên presence ngắn gọn cho tab Web đang hoạt động. */
function createPresenceSessionId() {
  return "sess_" + Date.now() + "_" + Math.random().toString(36).slice(2, 7);
}

/** Đọc host tổng đài đã lưu trong localStorage để ưu tiên khôi phục đúng site sau khi tải lại trang. */
function readStoredWazoHost() {
  try {
    return String(localStorage.getItem(SESSION_STORAGE_KEYS.host) || "").trim();
  } catch {
    /* Bỏ qua nếu trình duyệt hạn chế đọc localStorage trong ngữ cảnh sandbox. */
    return "";
  }
}

/** Quản lý xác thực Wazo, hồ sơ và vòng đời token; điều phối cleanup qua các dependency. */
export class AuthService {
  /**
   * Giữ SDK và dependency xác thực, chuẩn bị trạng thái session/refresh/heartbeat và thông tin
   * client của tab.
   */
  constructor({ sdk, phoneAdapter }) {
    this.sdk = sdk;
    this.sdkAuthentication = getSdkAuthenticationGate(sdk.Auth);
    this.phoneAdapter = phoneAdapter;
    this.singleIdProfile = null;
    this.singleIdCsrf = "";
    this.session = null;
    this.sdkCleanupPromise = Promise.resolve();
    this.singleIdLogoutPromise = Promise.resolve();
    this.host =
      readStoredWazoHost() ||
      import.meta.env?.VITE_WAZO_HOST ||
      DEFAULT_WAZO_HOST;
    this.clientId = "";
    this.mySessionId = "";
    this.currentSessionUuid = "";
    this.isSessionRevoked = false;
    this.sessionHealthTimer = null;
    this.isRefreshingToken = false;
    this.refreshPromise = null;
    this.refreshTokenRevoked = false;
    this.profileEmailLookupPromise = null;
    this.pendingProfileEmailUuid = "";
    this.getOrCreateBrowserClientId();
  }

  /** Gắn các dịch vụ cần cho vòng đời phiên tại điểm lắp ghép, tránh import vòng. */
  attachLifecycle({
    callService,
    eventConnection,
    contactService,
    historyService,
  }) {
    Object.assign(this, {
      callService,
      eventConnection,
      contactService,
      historyService,
    });
  }

  /** Trả URL gốc của tổng đài, bổ sung HTTPS khi cấu hình chỉ có host. */
  getHostUrl() {
    return this.host.startsWith("http") ? this.host : `https://${this.host}`;
  }

  /** Trả URL endpoint tổng đài để trình duyệt mở xác nhận tin cậy chứng chỉ TLS khi cần. */
  getWazoCertificateUrl() {
    return `${this.getHostUrl()}/api/websocketd/`;
  }

  /**
   * Kiểm tra trình duyệt có hoàn tất được TLS handshake tới tổng đài Wazo hay không.
   * Phân biệt lỗi timeout mạng (timedOut: true) với lỗi chứng chỉ/từ chối tức thời.
   */
  async probeWazoCertificateStatus({ timeoutMs = 6000 } = {}) {
    const controller =
      typeof AbortController !== "undefined" ? new AbortController() : null;
    let timedOut = false;
    const timeoutTimer = controller
      ? setTimeout(() => {
          timedOut = true;
          controller.abort();
        }, timeoutMs)
      : null;
    try {
      const options = {
        method: "HEAD",
        mode: "no-cors",
        cache: "no-store",
      };
      if (controller) {
        options.signal = controller.signal;
      }
      await fetch(`${this.getHostUrl()}/api/auth/0.1/status`, options);
      return { trusted: true, timedOut: false };
    } catch (error) {
      const isTimeoutAbort =
        error?.name === "TimeoutError" ||
        (timedOut && error?.name === "AbortError");
      return { trusted: false, timedOut: Boolean(isTimeoutAbort) };
    } finally {
      if (timeoutTimer !== null) clearTimeout(timeoutTimer);
    }
  }

  /**
   * Kiểm tra nhanh trình duyệt có hoàn tất được TLS handshake tới tổng đài Wazo hay không.
   * Trả true nếu đã tin cậy chứng chỉ, false nếu lỗi chứng chỉ hoặc không kết nối được mạng.
   */
  async probeWazoCertificate(options) {
    return (await this.probeWazoCertificateStatus(options)).trusted;
  }

  /** Đọc an toàn giá trị từ sessionStorage; trả chuỗi rỗng nếu trình duyệt hạn chế storage theo tab. */
  _readSessionStorage(key) {
    try {
      return sessionStorage.getItem(key) || "";
    } catch {
      /* Trình duyệt có thể chặn sessionStorage trong ngữ cảnh ẩn danh hoặc sandbox. */
      return "";
    }
  }

  /** Ghi an toàn giá trị vào sessionStorage mà không làm gián đoạn luồng đăng nhập khi storage bị khóa. */
  _writeSessionStorage(key, value) {
    try {
      sessionStorage.setItem(key, value);
    } catch {
      /* Bỏ qua nếu trình duyệt không cho phép ghi sessionStorage. */
    }
  }

  /** Xóa các khóa nhận diện riêng của tab trong sessionStorage khi đăng xuất hoặc thu hồi phiên. */
  _clearTabSessionStorage() {
    try {
      for (const key of Object.values(TAB_STORAGE_KEYS)) {
        sessionStorage.removeItem(key);
      }
    } catch {
      /* Bỏ qua nếu trình duyệt hạn chế quyền truy cập sessionStorage. */
    }
  }

  /** Đọc số máy lẻ từ đối tượng session của SDK một cách an toàn khi tài khoản chưa có SIP line. */
  _readSessionPrimaryNumber(session) {
    try {
      const ext = session?.primaryNumber?.();
      return ext ? String(ext).trim() : "";
    } catch {
      /* SDK có thể chưa gán line hoặc ném lỗi khi gọi primaryNumber(). */
      return "";
    }
  }

  /**
   * Đồng bộ các trường nhận diện cơ bản từ session SDK vào localStorage và userSessionState làm
   * nguồn dữ liệu tức thời trước khi nạp đầy đủ hồ sơ Confd.
   */
  _syncSessionIdentityFromSession(session) {
    this.currentSessionUuid =
      session.sessionUuid ||
      localStorage.getItem(SESSION_STORAGE_KEYS.sessionUuid) ||
      "";
    if (this.currentSessionUuid) {
      localStorage.setItem(
        SESSION_STORAGE_KEYS.sessionUuid,
        this.currentSessionUuid,
      );
    }
    if (session.uuid) {
      localStorage.setItem(SESSION_STORAGE_KEYS.userUuid, session.uuid);
      userSessionState.userUuid = session.uuid;
    }
    const exten = this._readSessionPrimaryNumber(session);
    if (exten) {
      localStorage.setItem(SESSION_STORAGE_KEYS.extension, exten);
      userSessionState.extension = exten;
    }
    if (session.profile?.department) {
      const dept = session.profile.department;
      localStorage.setItem(SESSION_STORAGE_KEYS.department, dept);
      userSessionState.department = dept;
    }
    userSessionState.displayName = this.getCurrentDisplayName();
  }

  /** Lưu hồ sơ người dùng đã chuẩn hóa vào SSOT reactive và các khóa localStorage chuẩn. */
  _persistUserProfile(profile) {
    Object.assign(userSessionState, profile);
    localStorage.setItem(SESSION_STORAGE_KEYS.userUuid, profile.userUuid);
    localStorage.setItem(SESSION_STORAGE_KEYS.extension, profile.extension);
    localStorage.setItem(SESSION_STORAGE_KEYS.username, profile.displayName);
    localStorage.setItem(SESSION_STORAGE_KEYS.department, profile.department);
  }

  /** Xóa toàn bộ khóa phiên trong storage và đưa userSessionState về trạng thái rỗng sạch. */
  _clearPersistedSessionData({ clearSiteSelection = false } = {}) {
    for (const key of CLEARABLE_SESSION_KEYS) {
      localStorage.removeItem(key);
    }
    if (clearSiteSelection) {
      localStorage.removeItem(SESSION_STORAGE_KEYS.selectedSite);
      localStorage.removeItem(SESSION_STORAGE_KEYS.host);
      this.host = import.meta.env?.VITE_WAZO_HOST || DEFAULT_WAZO_HOST;
    }
    this._clearTabSessionStorage();
    clearFailedAvatars();
    this.profileEmailLookupPromise = null;
    this.pendingProfileEmailUuid = "";
    userSessionState.extension = "";
    userSessionState.userUuid = "";
    userSessionState.displayName = "";
    userSessionState.department = "";
    userSessionState.directoryDepartment = "";
    userSessionState.email = "";
    userSessionState.siteKey = "";
    userSessionState.siteLabel = "";
    userSessionState.extensionDigits = resolveExtensionDigits();
  }

  /** Lưu thông tin site đang kết nối (key, label, số chữ số máy lẻ) vào storage và state chung. */
  _persistSiteMetadata(site) {
    if (!site || typeof site !== "object") return;
    const siteKey = String(site.key || "").trim();
    const siteLabel = String(site.label || siteKey || "").trim();
    const extensionDigits = resolveExtensionDigits(site.extension_digits);
    if (siteKey) {
      localStorage.setItem(SESSION_STORAGE_KEYS.siteKey, siteKey);
      localStorage.setItem(SESSION_STORAGE_KEYS.selectedSite, siteKey);
      userSessionState.siteKey = siteKey;
    }
    if (siteLabel) {
      localStorage.setItem(SESSION_STORAGE_KEYS.siteLabel, siteLabel);
      userSessionState.siteLabel = siteLabel;
    }
    localStorage.setItem(
      SESSION_STORAGE_KEYS.extensionDigits,
      String(extensionDigits),
    );
    userSessionState.extensionDigits = extensionDigits;
    if (site.wazo_url && String(site.wazo_url).startsWith("https://")) {
      this.host = site.wazo_url;
      localStorage.setItem(SESSION_STORAGE_KEYS.host, site.wazo_url);
    }
  }

  /** Đọc mã site đang dùng hoặc vừa chọn để giữ đúng tổng đài khi quay lại đăng nhập. */
  getSelectedSiteKey() {
    try {
      return (
        userSessionState.siteKey ||
        localStorage.getItem(SESSION_STORAGE_KEYS.siteKey) ||
        localStorage.getItem(SESSION_STORAGE_KEYS.selectedSite) ||
        ""
      );
    } catch {
      /* Bỏ qua nếu trình duyệt hạn chế đọc localStorage. */
      return userSessionState.siteKey || "";
    }
  }

  /** Tải danh sách site công khai từ backend; trả danh sách rỗng nếu backend cũ chưa hỗ trợ. */
  async loadAvailableSites() {
    try {
      const catalog = await fetchPublicSites();
      const items = Array.isArray(catalog?.items) ? catalog.items : [];
      const defaultSite = String(
        catalog?.default_site || items[0]?.key || "",
      ).trim();
      return { items, default_site: defaultSite };
    } catch (error) {
      logger.warn(
        "AUTH",
        "Không tải được danh sách site công khai:",
        error?.message || error,
      );
      return { items: [], default_site: "" };
    }
  }

  /** Lấy hoặc tạo mã client dùng chung giữa các tab trong localStorage để khớp với refresh token. */
  getOrCreateBrowserClientId() {
    let storedClientId = "";
    try {
      storedClientId =
        localStorage.getItem(SESSION_STORAGE_KEYS.clientId) || "";
    } catch {
      /* Bỏ qua nếu trình duyệt chặn đọc localStorage trong ngữ cảnh ẩn danh hoặc sandbox. */
      storedClientId = "";
    }
    if (!storedClientId) {
      const rand =
        typeof crypto !== "undefined" && crypto.randomUUID
          ? crypto.randomUUID().slice(0, 8)
          : Math.random().toString(36).slice(2, 10);
      storedClientId = `web_${rand}`;
      try {
        localStorage.setItem(SESSION_STORAGE_KEYS.clientId, storedClientId);
      } catch {
        /* Bỏ qua nếu trình duyệt chặn ghi localStorage trong ngữ cảnh ẩn danh hoặc sandbox. */
      }
    }
    this.clientId = storedClientId;
    return storedClientId;
  }

  /** Cấu hình SDK bằng host và client ID trước khi đăng nhập hoặc khôi phục. */
  initializeAuthentication() {
    const cleanHost = (this.host || DEFAULT_WAZO_HOST)
      .trim()
      .replace(/^https?:\/\//, "")
      .replace(/\/+$/, "");
    const cId = this.getOrCreateBrowserClientId();
    this.sdk.Auth.init(cId);
    this.sdk.Auth.setClientId(cId);
    this.sdk.Auth.setHost(cleanHost);
    this.phoneAdapter.disableSdkAutomaticHold();
    logger.info("AUTH", "Đã khởi tạo SDK xác thực tổng đài.");
  }

  /**
   * Kết nối WebRTC Phone sau khi phiên Wazo đã sẵn sàng; chỉ ghi cảnh báo nếu SIP chưa kết nối
   * được để không làm mất phiên đăng nhập chính.
   */
  async _connectPhoneDuringBootstrap() {
    try {
      await this.callService.connect();
    } catch (phoneError) {
      logger.warn(
        "SIP",
        "Kết nối WebRTC Phone cảnh báo (vẫn duy trì phiên login)",
        phoneError.message,
      );
    }
  }

  /**
   * Đồng bộ trạng thái Trực tuyến kèm Session ID lên dịch vụ Presence tổng đài và bật lịch kiểm
   * tra tính hợp lệ định kỳ của phiên.
   */
  async _activateSessionPresence(
    sessionContext,
    { reuseExistingSessionId = false } = {},
  ) {
    this.mySessionId =
      (reuseExistingSessionId &&
        this._readSessionStorage(TAB_STORAGE_KEYS.sessionId)) ||
      createPresenceSessionId();
    this._writeSessionStorage(TAB_STORAGE_KEYS.sessionId, this.mySessionId);
    this.isSessionRevoked = false;
    try {
      await this.updatePresence("available", this.mySessionId);
    } catch (presenceError) {
      if (presenceError?.name !== "StaleSessionError") {
        logger.warn(
          "API",
          "Không đồng bộ được presence sau xác thực:",
          presenceError?.message || presenceError,
        );
      }
    }
    assertSessionContext(sessionContext);
    this.startSessionHealthCheck();
  }

  /** Gắn session, profile, WebSocket và SIP sau khi xác thực Single ID thành công. */
  async completeAuthenticatedSession(authenticatedSession, username, context) {
    assertSessionContext(context);
    // Bảo vệ ranh giới xác thực: không lưu credential hoặc khởi chạy WebSocket/SIP khi không có token.
    if (!authenticatedSession?.token)
      throw localizedError("logic.auth.invalidServerSession");
    this.session = authenticatedSession;

    localStorage.setItem(SESSION_STORAGE_KEYS.token, this.session.token);
    localStorage.setItem(
      SESSION_STORAGE_KEYS.refreshToken,
      this.session.refreshToken || "",
    );
    this._syncSessionIdentityFromSession(this.session);
    await this.synchronizeUserProfile(this.session, username);
    this.historyService.reload();
    logger.success(
      "AUTH",
      `Đăng nhập Wazo thành công! UUID: ${this.session.uuid || "N/A"}`,
    );

    // Thu hồi phiên và refresh token cũ để giữ một phiên đang hoạt động.
    // Chốt chặn an toàn: Chỉ thực hiện khi có đầy đủ sessionUuid và clientId hợp lệ.
    if (this.session.uuid && this.currentSessionUuid && this.clientId) {
      try {
        await this.revokeOtherDeviceSessions(
          this.session.uuid,
          this.currentSessionUuid,
          this.clientId,
        );
      } catch (error) {
        logger.warn(
          "AUTH",
          "Lỗi khi thu hồi phiên thiết bị khác:",
          error.message,
        );
      }
    } else {
      logger.warn(
        "AUTH",
        "Chốt chặn an toàn: Bỏ qua thu hồi phiên khác do thiếu sessionUuid hoặc clientId hợp lệ.",
      );
    }

    // Không để login đã bị hủy kết nối SIP sau khi chờ cleanup các phiên cũ.
    assertSessionContext({
      epoch: context.epoch,
      userUuid: this.session?.uuid || "",
    });
    const authenticatedContext = captureSessionContext();
    this.eventConnection.connect();

    // Tự động kết nối WebRTC Phone sau khi login thành công.
    await this._connectPhoneDuringBootstrap();
    assertSessionContext(authenticatedContext);

    // Tự động đồng bộ trạng thái Trực tuyến kèm Session ID lên dịch vụ Presence tổng đài.
    await this._activateSessionPresence(authenticatedContext);

    return this.session;
  }

  /** Bắt đầu đăng nhập bằng điều hướng cửa sổ tới site đã chọn (nếu có), không dùng fetch để mở trang IdP. */
  beginSingleIdLogin(siteKey = "") {
    const normalizedSite = String(siteKey || "").trim();
    if (normalizedSite) {
      try {
        localStorage.setItem(SESSION_STORAGE_KEYS.selectedSite, normalizedSite);
      } catch {
        /* Bỏ qua nếu trình duyệt chặn ghi localStorage trong ngữ cảnh ẩn danh hoặc sandbox. */
      }
      window.location.assign(
        `/api/auth/login?site=${encodeURIComponent(normalizedSite)}`,
      );
      return;
    }
    window.location.assign("/api/auth/login");
  }

  /** Lấy hồ sơ đã xác minh và CSRF token; không nhận token IdP trên trình duyệt. */
  async getSingleIdProfile(expectedUserUuid = "") {
    const data = await requestSingleId("user_info");
    this.singleIdProfile =
      !expectedUserUuid || data.wazo_user_uuid === expectedUserUuid
        ? data.profile
        : null;
    this.singleIdCsrf = data.csrf_token;
    if (
      expectedUserUuid &&
      data?.site &&
      data.wazo_user_uuid === expectedUserUuid
    ) {
      this._persistSiteMetadata(data.site);
    } else if (
      !expectedUserUuid &&
      data?.site?.wazo_url &&
      String(data.site.wazo_url).startsWith("https://")
    ) {
      this.host = data.site.wazo_url;
    }
    return data;
  }

  /** Gửi riêng mã sự cố Web được hỗ trợ bằng cookie Single ID, bất kể lỗi gửi log không chặn thao tác. */
  async reportClientIncident(code) {
    if (!CLIENT_INCIDENT_CODES.has(code) || !this.singleIdCsrf) return;
    try {
      await requestSingleId("incidents", {
        method: "POST",
        headers: { "X-CSRF-Token": this.singleIdCsrf },
        body: JSON.stringify({ code }),
      });
    } catch {
      /* Phiên có thể vừa hết hạn hoặc mạng lỗi; sự cố cục bộ vẫn được báo cho người dùng. */
    }
  }

  /** Ghi lượt mở và đăng ký thoại của phiên Web bằng cookie Single ID và CSRF hiện hành. */
  async recordWebUsage(body, signal) {
    const csrf =
      this.singleIdCsrf ||
      (await requestSingleId("user_info", { signal })).csrf_token;
    if (!csrf) return false;
    await requestSingleId("web-usage", {
      method: "POST",
      headers: { "X-CSRF-Token": csrf },
      body: JSON.stringify(body),
      signal,
      keepalive: true,
    });
    return true;
  }

  /** Gửi yêu cầu chuyển site lên hàng chờ quản trị với phiên Single ID hiện hành. */
  async requestSiteChange(toSite, reason = "", csrfToken = "") {
    let csrf = csrfToken || this.singleIdCsrf;
    if (!csrf) csrf = (await requestSingleId("user_info", {}, null)).csrf_token;
    return requestSiteChange(toSite, reason, csrf);
  }

  /** Hủy phiên backend có cookie/CSRF; gọi trước khi dọn scope của Web. */
  async endSingleIdSession() {
    let csrf = this.singleIdCsrf;
    const profile = this.singleIdProfile;
    if (!csrf) csrf = (await requestSingleId("user_info", {}, null)).csrf_token;
    await requestSingleId(
      "logout",
      { method: "POST", headers: { "X-CSRF-Token": csrf } },
      null,
    );
    if (this.singleIdProfile === profile) {
      this.singleIdCsrf = "";
      this.singleIdProfile = null;
    }
  }

  /**
   * Thu hồi cookie phiên Single ID ở nền khi rời trang hoặc đăng xuất; lỗi mạng chỉ ghi cảnh báo
   * để không chặn cleanup cục bộ và trả về promise để caller có thể chờ trước khi điều hướng.
   */
  _endSingleIdSessionInBackground(contextLabel) {
    /** Ghi nhận lỗi thu hồi phiên Single ID ở nền mà không phát sinh unhandled rejection. */
    const handleEndSessionError = (error) => {
      if (error?.name !== "StaleSessionError") {
        logger.warn("AUTH", `${contextLabel}:`, error?.message || error);
      }
    };
    return this.endSingleIdSession().catch(handleEndSessionError);
  }

  /** Hủy giao dịch đang chờ khi rời callback; thu hồi cookie backend và vô hiệu scope SDK. */
  cancelSingleIdLogin() {
    this._endSingleIdSessionInBackground(
      "Không thu hồi được phiên Single ID tạm khi hủy",
    );
    this.logout({ preserveSingleId: true });
  }

  /** Xin token user từ backend và xác minh SDK trước khi dùng chung luồng hoàn tất đăng nhập. */
  async completeSingleIdLogin(csrfToken, siteKey = "") {
    this.sdkAuthentication.assertCanAuthenticate();
    const profile = this.singleIdProfile;
    const cleanup = this.logout({ preserveSingleId: true });
    const context = captureSessionContext();
    await cleanup;
    assertSessionContext(context);
    this.singleIdProfile = profile;
    this.singleIdCsrf = csrfToken;
    const normalizedSite = String(siteKey || "").trim();
    const requestPayload = {
      client_id: this.getOrCreateBrowserClientId(),
      ...(normalizedSite ? { site: normalizedSite } : {}),
    };
    try {
      const data = await requestSingleId(
        "wazo-session",
        {
          method: "POST",
          headers: { "X-CSRF-Token": csrfToken },
          body: JSON.stringify(requestPayload),
        },
        context,
      );
      assertSessionContext(context);
      // Chỉ tiếp tục xác minh SDK khi backend cấp đủ token, user_uuid và host HTTPS hợp lệ.
      if (
        !data.token ||
        !data.user_uuid ||
        !String(data.host || "").startsWith("https://")
      )
        throw localizedError("logic.auth.invalidWazoSession");
      this.singleIdProfile = data.profile || profile;
      this.host = data.host;
      const session = await this.validateSdkSession(
        data.token,
        data.refresh_token,
        context,
      );
      assertSessionContext(context);
      if (!session) {
        const tlsReachable = await this.probeWazoCertificate();
        if (!tlsReachable) {
          throw Object.assign(
            localizedError("logic.auth.certificateUntrusted"),
            {
              code: "WAZO_CERTIFICATE_UNTRUSTED",
            },
          );
        }
        throw Object.assign(
          localizedError("logic.auth.wazoSessionUnverified"),
          {
            code: "WAZO_SDK_SESSION_INVALID",
          },
        );
      }
      // Không chấp nhận session SDK nếu UUID trả về lệch với user được Single ID liên kết.
      if (session.uuid !== data.user_uuid)
        throw localizedError("logic.auth.identityMismatch");
      localStorage.setItem(SESSION_STORAGE_KEYS.host, data.host);
      if (data.site) {
        this._persistSiteMetadata(data.site);
      }
      return await this.completeAuthenticatedSession(
        session,
        data.username,
        context,
      );
    } catch (error) {
      if (captureSessionContext().epoch === context.epoch)
        this.logout({ preserveSingleId: true });
      throw error;
    }
  }

  /**
   * Thử cứu phiên khi access token cũ hết hạn tự nhiên bằng cách gọi refresh token và xác nhận
   * lại qua SDK trong cùng context khôi phục.
   */
  async _recoverSessionWithRefreshToken(refreshToken, restoreContext) {
    logger.info(
      "AUTH",
      "Auth Token cũ đã hết hạn (1 giờ), đang tự động khôi phục phiên bằng Refresh Token...",
    );
    const refreshed = await this.refreshAccessToken();
    assertSessionContext(restoreContext);
    if (!refreshed) return null;
    const newToken = this.getToken();
    // Tổng đài có thể trả refresh token mới; phiên SDK phải dùng cặp token vừa được lưu.
    const newRefreshToken =
      localStorage.getItem(SESSION_STORAGE_KEYS.refreshToken) || refreshToken;
    const refreshedSession = await this.validateSdkSession(
      newToken,
      newRefreshToken,
      restoreContext,
    );
    assertSessionContext(restoreContext);
    if (refreshedSession) return refreshedSession;
    return {
      token: newToken,
      refreshToken: newRefreshToken,
      sessionUuid: localStorage.getItem(SESSION_STORAGE_KEYS.sessionUuid) || "",
      uuid: localStorage.getItem(SESSION_STORAGE_KEYS.userUuid) || "",
    };
  }

  /** Khôi phục token đã lưu; phản hồi muộn không được ghi đè phiên mới. */
  async restoreSession() {
    const restoreContext = captureSessionContext();
    const token = localStorage.getItem(SESSION_STORAGE_KEYS.token);
    const refreshToken = localStorage.getItem(
      SESSION_STORAGE_KEYS.refreshToken,
    );
    if (token) {
      try {
        logger.info(
          "AUTH",
          "Đang khôi phục phiên làm việc Wazo từ Token lưu trữ...",
        );
        // Chỉ thử tiếp tục phiên tổng đài khi cookie Single ID còn hợp lệ.
        await requestSingleId("user_info", {}, restoreContext);
        assertSessionContext(restoreContext);
        const restoredSession = await this.validateSdkSession(
          token,
          refreshToken,
          restoreContext,
        );
        assertSessionContext(restoreContext);
        this.session = restoredSession;

        // Nếu token 1 giờ đã hết hạn tự nhiên trong lúc đóng tab/trình duyệt, tự động cứu phiên
        // bằng Refresh Token.
        if (!this.session && refreshToken) {
          this.session = await this._recoverSessionWithRefreshToken(
            refreshToken,
            restoreContext,
          );
        }

        if (this.session) {
          this._syncSessionIdentityFromSession(this.session);
          await this.getSingleIdProfile(this.session.uuid);
          assertSessionContext(restoreContext);
          // Cookie của một người khác không được khôi phục credential tổng đài đang lưu trong máy.
          if (!this.singleIdProfile)
            throw localizedError("logic.auth.recoveryEnded");
          await this.synchronizeUserProfile(
            this.session,
            this.getCurrentDisplayName(),
          );
          this.historyService.reload();
          logger.success(
            "AUTH",
            "Đã khôi phục phiên đăng nhập Wazo từ Token thành công!",
          );
          this.eventConnection.connect();
          await this._connectPhoneDuringBootstrap();
          const connectedContext = captureSessionContext();
          // Không tiếp tục cập nhật presence nếu người dùng đã đăng xuất/đổi phiên trong lúc chờ SIP.
          if (connectedContext.epoch !== restoreContext.epoch)
            throw localizedError("logic.auth.recoveryEnded");
          await this._activateSessionPresence(connectedContext, {
            reuseExistingSessionId: true,
          });
          return true;
        }
      } catch (error) {
        logger.warn(
          "AUTH",
          "Không thể khôi phục phiên Wazo từ Token cũ",
          error.message,
        );
      }
    }
    // Không giữ token bị từ chối làm bằng chứng đăng nhập. Phản hồi phiên cũ không được logout
    // phiên mới. Chờ POST /api/auth/logout hoàn tất trước khi App chuyển hướng tới /api/auth/login.
    if (captureSessionContext().epoch === restoreContext.epoch) {
      const cleanup = this.logout();
      // Nếu validateToken vẫn đang bị treo trong SDK gate, chỉ chờ thu hồi cookie Single ID để
      // không khóa vô hạn luồng khôi phục phiên.
      await (this.sdkAuthentication.isAuthenticationPending
        ? this.singleIdLogoutPromise
        : cleanup);
    }
    return false;
  }

  /**
   * Gửi lệnh giải tán hội nghị do mình làm host trước khi xóa credential; ghi cảnh báo nếu server
   * chưa xác nhận để phiên mới tiếp tục dọn dẹp.
   */
  async _cleanupHostedGroupSession(cleanupSnapshot) {
    const confirmed =
      await this.callService.callControlApi.cleanupSessionCalls(
        cleanupSnapshot,
      );
    if (!confirmed) {
      logger.warn(
        "CALL",
        "Cleanup phiên cũ chưa được server xác nhận; phiên mới cần dọn bằng token hợp lệ.",
      );
    }
  }

  /** Cập nhật trạng thái ngoại tuyến an toàn khi logout; bỏ qua nếu hàm đồng bộ từ chối trong lúc dọn phiên. */
  _clearPresenceSafely() {
    /** Bỏ qua lỗi cập nhật presence khi phiên đang được thu hồi/đăng xuất. */
    const ignorePresenceLogoutError = () => {};
    try {
      Promise.resolve(this.updatePresence("unavailable", "Ngoại tuyến")).catch(
        ignorePresenceLogoutError,
      );
    } catch {
      /* Bỏ qua nếu hàm đồng bộ presence ném lỗi trong lúc dọn phiên. */
    }
  }

  /** Cúp nhánh gọi chính an toàn khi đăng xuất mà không làm gián đoạn chuỗi cleanup còn lại. */
  _hangupPrimarySessionSafely(primarySession) {
    /** Bỏ qua lỗi hangup vì nhánh SIP hoặc SDK có thể đã ngắt trước đó. */
    const ignoreHangupError = () => {};
    try {
      Promise.resolve(this.sdk.Phone.hangup(primarySession)).catch(
        ignoreHangupError,
      );
    } catch {
      /* SDK đã ngắt kết nối SIP. */
    }
  }

  /** Ghi cảnh báo khi SDK Auth không hoàn tất logout từ xa để không làm treo quy trình đăng xuất cục bộ. */
  _handleSdkLogoutError(error) {
    logger.warn("AUTH", "SDK chưa hoàn tất logout từ xa:", error.message);
  }

  /** Kết thúc phiên, ngắt kết nối và yêu cầu các dịch vụ dọn state. */
  logout({
    revoked = false,
    preserveSingleId = false,
    clearSiteSelection = false,
  } = {}) {
    // Kiểm tra sự tồn tại phiên Single ID trước khi xóa localStorage để giữ đúng cờ thu hồi cookie.
    const shouldEndSingleId =
      !preserveSingleId &&
      Boolean(
        this.singleIdCsrf ||
        this.singleIdProfile ||
        localStorage.getItem(SESSION_STORAGE_KEYS.loggedIn) === "true",
      );
    this.singleIdLogoutPromise = shouldEndSingleId
      ? this._endSingleIdSessionInBackground(
          "Không thu hồi được phiên Single ID khi đăng xuất",
        )
      : Promise.resolve();
    // Snapshot chỉ dùng để kết thúc tài nguyên cũ, không tái công bố trạng thái đã đăng xuất.
    const group = this.callService.groupCallService.state;
    const cleanupSnapshot =
      group.isGroupCall && group.isGroupHost
        ? {
            token: this.session?.token || "",
            host: this.getHostUrl(),
            conferenceId: group.activeAdhocConferenceId,
            callIds: [...group.extensionToWazoCallIdMap.values()],
          }
        : null;
    const primarySession =
      this.callService.currentCallSession || callState.activeCall?.session;
    const previousSession = this.session;
    const sdkNeedsCleanup =
      Boolean(previousSession) ||
      this.sdkAuthentication.isAuthenticationPending;
    this.isSessionRevoked = revoked;
    invalidateSession();
    this.profileEmailLookupPromise = null;
    this.pendingProfileEmailUuid = "";
    this.isRefreshingToken = false;
    this.refreshPromise = null;
    logger.clearLogs();
    logger.info("AUTH", "Thực hiện đăng xuất khỏi hệ thống Wazo...");
    this._clearPresenceSafely();
    if (cleanupSnapshot) {
      this._cleanupHostedGroupSession(cleanupSnapshot);
    }
    if (primarySession) {
      this._hangupPrimarySessionSafely(primarySession);
    }
    this.callService.finalizeCallTermination("ended", null, true, false);
    this.eventConnection.disconnect();
    this.singleIdProfile = null;
    this.singleIdCsrf = "";
    this.session = null;

    /** Chuyển tiếp lỗi cleanup SDK về handler có tên khi phiên logout từ xa gặp sự cố. */
    const onSdkLogoutRejected = (error) => this._handleSdkLogoutError(error);
    // Xếp cleanup sau request xác thực còn chạy, trước mọi lần initialize/logIn tiếp theo.
    this.sdkCleanupPromise = this.sdkAuthentication
      .logout(sdkNeedsCleanup)
      .catch(onSdkLogoutRejected);

    if (clearSiteSelection) {
      this.contactService.clearRecentContacts?.();
    }
    this._clearPersistedSessionData({ clearSiteSelection });
    this.clientId = "";
    this.stopSessionHealthCheck();
    this.mySessionId = "";
    this.currentSessionUuid = "";
    this.isSessionRevoked = revoked;

    // Dọn dẹp phòng vệ Wazo.Phone event listeners và ngắt kết nối SIP Phone.
    try {
      this.callService.detachPhoneListeners();
      this.callService.disconnect();
    } catch (error) {
      logger.warn("SIP", "Lỗi khi dọn dẹp Phone trong logout:", error);
    } finally {
      this.callService.listenersAttached = false;
    }

    callState.isRegistered = false;
    callState.activeCall = null;
    callState.incomingCall = null;
    this.contactService.reset();
    this.historyService.reset();
    logger.info("AUTH", "Đã xóa toàn bộ token và phiên làm việc cục bộ.");
    /** Trả về trạng thái hoàn tất sau khi cả cleanup SDK lẫn thu hồi cookie Single ID đều xong. */
    const finishLogoutCleanup = () => undefined;
    return Promise.all([
      this.sdkCleanupPromise,
      this.singleIdLogoutPromise,
    ]).then(finishLogoutCleanup);
  }

  /** Kiểm tra sự tồn tại token; không đồng nghĩa SIP đã đăng ký thành công. */
  isAuthenticated() {
    return (
      !this.isSessionRevoked &&
      Boolean(
        this.session?.token || localStorage.getItem(SESSION_STORAGE_KEYS.token),
      )
    );
  }

  /** Lấy access token của phiên hiện tại để gọi Wazo API. */
  getToken() {
    if (this.isSessionRevoked) return "";
    return (
      this.session?.token ||
      localStorage.getItem(SESSION_STORAGE_KEYS.token) ||
      ""
    );
  }

  /** Lấy máy lẻ từ hồ sơ SDK hoặc thông tin phiên đã khôi phục. */
  getCurrentExtension() {
    const sdkExtension = this._readSessionPrimaryNumber(this.session);
    if (sdkExtension) return sdkExtension;
    const stored =
      localStorage.getItem(SESSION_STORAGE_KEYS.extension) ||
      localStorage.getItem("smartcall_user_exten") ||
      localStorage.getItem("smartcall_sip_user") ||
      "";
    return String(stored).trim();
  }

  /** Trả UUID người dùng hiện tại để xác định chủ sở hữu dữ liệu. */
  getCurrentUserUuid() {
    return (
      this.session?.uuid ||
      localStorage.getItem(SESSION_STORAGE_KEYS.userUuid) ||
      ""
    );
  }

  /** Thu hồi phiên cục bộ và thông báo giao diện khi máy chủ xác nhận token bị hủy. */
  handleSessionRevocation() {
    if (!this.isAuthenticated() || this.isSessionRevoked) return;
    this.logout({ revoked: true });
    logger.warn(
      "AUTH",
      "Phiên đã bị thu hồi; token, tác vụ và cache đã được vô hiệu hóa.",
    );
    window.dispatchEvent(new CustomEvent("smartcall-session-kicked"));
  }

  /** Xóa từng session trên các thiết bị khác ngoại trừ session hiện tại. */
  async _deletePreviousSession({ host, token, userUuid, sessionUuid, fetch }) {
    try {
      const delRes = await fetch(
        `${host}/api/auth/0.1/users/${userUuid}/sessions/${sessionUuid}`,
        {
          method: "DELETE",
          headers: {
            "X-Auth-Token": token,
            Accept: "application/json",
          },
          signal: AbortSignal.timeout(4000),
        },
      );
      logger.info(
        "AUTH",
        `Đã thu hồi session cũ: ${sessionUuid} -> Status: ${delRes.status}`,
      );
    } catch (deleteError) {
      logger.warn(
        "AUTH",
        `Lỗi khi thu hồi session ${sessionUuid}:`,
        deleteError.message,
      );
    }
  }

  /**
   * Thu hồi danh sách session cũ của cùng tài khoản; dọn hội nghị cũ đang host trước khi xóa
   * session để giữ nguyên quyền xử lý hội nghị hợp lệ.
   */
  async _revokePreviousSessionsList({
    host,
    token,
    userUuid,
    currentSessionUuid,
    sessionContext,
    fetch,
  }) {
    try {
      logger.info(
        "AUTH",
        `[Bước 1/2] Thu hồi các sessions cũ của user [${userUuid}] (loại trừ session: ${currentSessionUuid})...`,
      );
      const res = await fetch(
        `${host}/api/auth/0.1/users/${userUuid}/sessions`,
        {
          headers: {
            "X-Auth-Token": token,
            Accept: "application/json",
          },
          signal: AbortSignal.timeout(5000),
        },
      );

      // Chỉ sử dụng response HTTP thành công; mã lỗi đi qua nhánh xử lý thất bại thay vì báo thành
      // công giả.
      if (!res.ok) {
        logger.warn(
          "AUTH",
          `Không thể lấy danh sách sessions từ Wazo Auth (${res.status})`,
        );
        return;
      }

      const data = await res.json();
      const items = Array.isArray(data.items) ? data.items : [];
      /** Xác định item thuộc thiết bị khác để giải tán hội nghị tồn dư trước khi thu hồi token cũ. */
      const hasOtherSession = (item) =>
        isOtherDeviceSession(item, currentSessionUuid);
      if (items.some(hasOtherSession)) {
        await this.callService.callControlApi.endPreviousHostedConferences(
          sessionContext,
        );
        assertSessionContext(sessionContext);
      }
      for (const sessionItem of items) {
        if (isOtherDeviceSession(sessionItem, currentSessionUuid)) {
          await this._deletePreviousSession({
            host,
            token,
            userUuid,
            sessionUuid: sessionItem.uuid,
            fetch,
          });
        }
      }
    } catch (error) {
      logger.warn(
        "AUTH",
        "Lỗi trong quá trình thu hồi sessions cũ:",
        error.message,
      );
    }
  }

  /** Xóa refresh token theo clientId của thiết bị cũ để ngăn tự động cấp lại access token. */
  async _deleteClientRefreshToken({ host, token, userUuid, clientId, fetch }) {
    try {
      const delRes = await fetch(
        `${host}/api/auth/0.1/users/${userUuid}/tokens/${encodeURIComponent(clientId)}`,
        {
          method: "DELETE",
          headers: {
            "X-Auth-Token": token,
            Accept: "application/json",
          },
          signal: AbortSignal.timeout(4000),
        },
      );
      logger.info(
        "AUTH",
        `Đã xóa refresh_token của client cũ: ${clientId} -> Status: ${delRes.status}`,
      );
    } catch (deleteError) {
      logger.warn(
        "AUTH",
        `Lỗi khi xóa refresh_token của client ${clientId}:`,
        deleteError.message,
      );
    }
  }

  /** Thu hồi toàn bộ refresh token của các client cũ ngoại trừ client hiện tại. */
  async _revokePreviousRefreshTokens({
    host,
    token,
    userUuid,
    currentClientId,
    fetch,
  }) {
    try {
      logger.info(
        "AUTH",
        `[Bước 2/2] Thu hồi các refresh tokens cũ của user [${userUuid}] (loại trừ clientId: ${currentClientId})...`,
      );
      const resTokens = await fetch(
        `${host}/api/auth/0.1/users/${userUuid}/tokens`,
        {
          headers: {
            "X-Auth-Token": token,
            Accept: "application/json",
          },
          signal: AbortSignal.timeout(5000),
        },
      );

      if (!resTokens.ok) {
        logger.warn(
          "AUTH",
          `Không thể lấy danh sách refresh tokens từ Wazo Auth (${resTokens.status})`,
        );
        return;
      }

      const dataTokens = await resTokens.json();
      const itemsTokens = Array.isArray(dataTokens.items)
        ? dataTokens.items
        : [];
      for (const tokenItem of itemsTokens) {
        const clientId = tokenItem.client_id || tokenItem.clientId;
        if (clientId && clientId !== currentClientId) {
          await this._deleteClientRefreshToken({
            host,
            token,
            userUuid,
            clientId,
            fetch,
          });
        }
      }
    } catch (error) {
      logger.warn(
        "AUTH",
        "Lỗi trong quá trình thu hồi refresh tokens cũ:",
        error.message,
      );
    }
  }

  /** Thu hồi các phiên thiết bị khác theo cơ chế Wazo hiện hành. */
  async revokeOtherDeviceSessions(
    userUuid,
    currentSessionUuid,
    currentClientId,
  ) {
    const sessionContext = captureSessionContext();
    const fetch = createSessionFetch(sessionContext);
    const token = this.getToken();
    // Thiếu token hoặc UUID thì không thể gọi endpoint quản trị phiên của user.
    if (!token || !userUuid) return;

    // Chốt chặn an toàn: Bắt buộc phải có currentSessionUuid và currentClientId hợp lệ để tránh tự
    // xóa phiên của chính mình.
    if (!currentSessionUuid || !currentClientId) {
      logger.warn(
        "AUTH",
        "Chốt chặn an toàn: Bỏ qua revokeOtherDevices do thiếu sessionUuid hoặc clientId hợp lệ.",
      );
      return;
    }

    const host = this.getHostUrl();
    await this._revokePreviousSessionsList({
      host,
      token,
      userUuid,
      currentSessionUuid,
      sessionContext,
      fetch,
    });
    await this._revokePreviousRefreshTokens({
      host,
      token,
      userUuid,
      currentClientId,
      fetch,
    });
  }

  /** Kiểm tra định kỳ sức khỏe token; thu hồi phiên cục bộ khi refresh token bị máy chủ từ chối. */
  async _pollSessionHealth() {
    if (!this.isAuthenticated() || this.isSessionRevoked) return;
    const isHealthy = await this.verifySessionHealth();
    // Chỉ ép đăng xuất khi refresh token đã bị thu hồi; tránh đá người dùng khi rớt mạng tạm thời.
    if (!isHealthy && this.refreshTokenRevoked) {
      logger.warn(
        "AUTH",
        "Token và Refresh Token không còn hợp lệ trên Wazo Auth, phiên đã kết thúc!",
      );
      this.handleSessionRevocation();
    }
  }

  /** Bắt đầu kiểm tra định kỳ tính hợp lệ của phiên; chỉ có một timer. */
  startSessionHealthCheck() {
    this.stopSessionHealthCheck();
    /** Gọi phương thức kiểm tra sức khỏe phiên trên đúng instance AuthService hiện tại. */
    const runSessionHealthPoll = () => this._pollSessionHealth();
    this.sessionHealthTimer = setInterval(
      runSessionHealthPoll,
      SESSION_HEALTH_POLL_INTERVAL_MS,
    );
  }

  /** Dừng kiểm tra phiên khi logout hoặc bị thu hồi quyền truy cập. */
  stopSessionHealthCheck() {
    if (this.sessionHealthTimer) {
      clearInterval(this.sessionHealthTimer);
      this.sessionHealthTimer = null;
    }
  }

  /** Lưu cặp token mới nhận từ API refresh vào storage, state phiên và Wazo Auth SDK. */
  _applyRefreshedTokenPayload(payload, fallbackRefreshToken) {
    const newToken = payload?.token;
    if (!newToken) return false;

    const newRefreshToken =
      payload?.refresh_token || payload?.refreshToken || fallbackRefreshToken;
    const newSessionUuid =
      payload?.session_uuid || payload?.sessionUuid || payload?.uuid;

    localStorage.setItem(SESSION_STORAGE_KEYS.token, newToken);
    localStorage.setItem(SESSION_STORAGE_KEYS.refreshToken, newRefreshToken);
    if (newSessionUuid) {
      localStorage.setItem(SESSION_STORAGE_KEYS.sessionUuid, newSessionUuid);
      this.currentSessionUuid = newSessionUuid;
    }

    if (this.session) {
      this.session.token = newToken;
      this.session.refreshToken = newRefreshToken;
      if (newSessionUuid) this.session.sessionUuid = newSessionUuid;
    } else {
      this.session = {
        token: newToken,
        refreshToken: newRefreshToken,
        sessionUuid: newSessionUuid,
        uuid:
          payload?.uuid ||
          localStorage.getItem(SESSION_STORAGE_KEYS.userUuid) ||
          "",
      };
    }

    try {
      this.sdk.Auth.setApiToken(newToken);
      this.sdk.Auth.setToken?.(newToken);
    } catch (error) {
      logger.warn(
        "AUTH",
        "Không cập nhật được token mới vào Wazo Auth SDK:",
        error?.message || error,
      );
    }

    this.refreshTokenRevoked = false;
    logger.success(
      "AUTH",
      "🎉 Đã làm mới Auth Token thành công! Phiên làm việc được duy trì liên tục.",
    );
    return true;
  }

  /** Thực thi request làm mới access token qua REST API và dọn cờ khóa khi vẫn thuộc đúng phiên. */
  async _executeTokenRefresh({
    host,
    clientId,
    refreshToken,
    sessionContext,
    fetch,
  }) {
    try {
      logger.info(
        "AUTH",
        `🔄 Đang gửi yêu cầu làm mới Auth Token tới Wazo Auth (client_id: ${clientId})...`,
      );

      // Gửi trực tiếp REST API POST /api/auth/0.1/token chuẩn theo DTO
      // WazoAuthRequest.forRefreshToken.
      const singleId = await requestSingleId("user_info", {}, sessionContext);
      assertSessionContext(sessionContext);
      if (
        !singleId.wazo_user_uuid ||
        singleId.wazo_user_uuid !== this.getCurrentUserUuid()
      ) {
        this.refreshTokenRevoked = true;
        return false;
      }
      const res = await fetch(`${host}/api/auth/0.1/token`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Accept: "application/json",
        },
        body: JSON.stringify({
          client_id: clientId,
          refresh_token: refreshToken,
          expiration: 3600,
        }),
        signal: AbortSignal.timeout(6000),
      });

      // Chỉ sử dụng response HTTP thành công; mã lỗi đi qua nhánh xử lý thất bại thay vì báo
      // thành công giả.
      if (res.ok) {
        const data = await res.json();
        const payload = data?.data || data;
        return this._applyRefreshedTokenPayload(payload, refreshToken);
      }
      if (res.status === 401 || res.status === 404 || res.status === 400) {
        logger.warn(
          "AUTH",
          `Refresh token đã bị thu hồi hoặc không hợp lệ trên máy chủ (HTTP ${res.status}).`,
        );
        this.refreshTokenRevoked = true;
        return false;
      }
      logger.warn(
        "AUTH",
        `Không thể làm mới token do lỗi máy chủ tạm thời (HTTP ${res.status}).`,
      );
      this.refreshTokenRevoked = false;
      return false;
    } catch (error) {
      logger.warn(
        "AUTH",
        "Lỗi mạng khi làm mới Auth Token qua Refresh Token:",
        error.message,
      );
      // Chỉ tác vụ/callback còn thuộc đúng phiên và đúng thế hệ được dùng kết quả; bỏ dữ liệu
      // đến muộn sau hủy/đổi phiên.
      if (isSessionContextCurrent(sessionContext))
        this.refreshTokenRevoked =
          error?.status === 401 || error?.status === 403;
      return false;
    } finally {
      // Chỉ tác vụ/callback còn thuộc đúng phiên và đúng thế hệ được dùng kết quả; bỏ dữ liệu
      // đến muộn sau hủy/đổi phiên.
      if (isSessionContextCurrent(sessionContext)) {
        this.isRefreshingToken = false;
        this.refreshPromise = null;
      }
    }
  }

  /** Làm mới token với một request dùng chung; không ghi kết quả của phiên cũ. */
  async refreshAccessToken() {
    // Giữ ranh giới SDK: không cho tác vụ xác thực mới chạy khi request/cleanup trước chưa kết
    // thúc an toàn.
    if (this.isSessionRevoked || this.sdkAuthentication.isAuthenticationPending)
      return false;
    const sessionContext = captureSessionContext();
    const fetch = createSessionFetch(sessionContext);
    if (this.isRefreshingToken) return this.refreshPromise;
    const refreshToken = localStorage.getItem(
      SESSION_STORAGE_KEYS.refreshToken,
    );
    if (!refreshToken) {
      logger.warn(
        "AUTH",
        "Không tìm thấy refresh_token trong localStorage để làm mới phiên.",
      );
      this.refreshTokenRevoked = true;
      return false;
    }

    const clientId = this.clientId || this.getOrCreateBrowserClientId();
    const host = this.getHostUrl();

    this.isRefreshingToken = true;
    this.refreshPromise = this._executeTokenRefresh({
      host,
      clientId,
      refreshToken,
      sessionContext,
      fetch,
    });

    return this.refreshPromise;
  }

  /** Kiểm chứng token với máy chủ và thử làm mới khi cần. */
  async verifySessionHealth(forceRefresh = false) {
    const sessionContext = captureSessionContext();
    const fetch = createSessionFetch(sessionContext);
    this.refreshTokenRevoked = false;
    const token = this.getToken();
    // Thiếu token thì dừng trước khi gọi server; không gửi request bằng credential rỗng hoặc tự
    // tạo token thay thế.
    if (!token) return false;

    if (forceRefresh) {
      const refreshed = await this.refreshAccessToken();
      if (refreshed) return true;
      if (this.refreshTokenRevoked) return false;
      return true; // Lỗi mạng tạm thời, không kick nhầm
    }

    try {
      const host = this.getHostUrl();
      const res = await fetch(`${host}/api/auth/0.1/token/${token}`, {
        method: "HEAD",
        signal: AbortSignal.timeout(3500),
      });
      // Phân biệt lỗi phiên bị từ chối với lỗi mạng/server tạm thời để tránh đăng xuất nhầm người
      // dùng.
      if (res.status === 401 || res.status === 404) {
        logger.info(
          "AUTH",
          "Token hết hạn trên máy chủ xác thực (401/404), đang kích hoạt làm mới tự động...",
        );
        const refreshed = await this.refreshAccessToken();
        if (refreshed) {
          return true;
        }
        if (this.refreshTokenRevoked) {
          return false;
        }
        return true; // Lỗi mạng tạm thời, không kick nhầm
      }
      return true;
    } catch (error) {
      if (error?.name !== "StaleSessionError") {
        logger.warn(
          "AUTH",
          "Lỗi mạng tạm thời khi kiểm tra sức khỏe phiên:",
          error?.message || error,
        );
      }
      return true; // Lỗi mạng tạm thời, không kick nhầm
    }
  }

  /** Lấy tên hiển thị từ hồ sơ SDK hoặc dữ liệu nhận diện đã xác nhận (Họ trước Tên). */
  getCurrentDisplayName() {
    try {
      const profile = this.session?.profile;
      if (profile?.lastName || profile?.firstName) {
        return [profile.lastName, profile.firstName]
          .filter(Boolean)
          .join(" ")
          .trim();
      }
    } catch {
      /* Dự phòng nếu getter hồ sơ SDK chưa sẵn sàng. */
    }
    return (
      localStorage.getItem(SESSION_STORAGE_KEYS.username) ||
      t("logic.auth.userFallback")
    );
  }

  /** Gửi presence theo contract Wazo, giữ metadata nhận diện client Web. */
  async updatePresence(state = "available", statusText = "") {
    const sessionContext = captureSessionContext();
    const fetch = createSessionFetch(sessionContext);
    const token = this.getToken();
    // Thiếu token thì dừng trước khi gọi server; không gửi request bằng credential rỗng hoặc tự
    // tạo token thay thế.
    if (!token) return false;

    const host = this.getHostUrl();
    const userUuid =
      this.session?.uuid ||
      localStorage.getItem(SESSION_STORAGE_KEYS.userUuid) ||
      "me";

    let baseStatus = statusText || (state === "available" ? "Sẵn sàng" : "Bận");
    let finalStatus = baseStatus;
    if (!finalStatus.includes("smartcall-web")) {
      finalStatus = this.clientId
        ? `${finalStatus}-smartcall-web-${this.clientId}`
        : `${finalStatus}-smartcall-web`;
    } else if (this.clientId && !finalStatus.includes(this.clientId)) {
      finalStatus = `${finalStatus}-${this.clientId}`;
    }

    logger.info(
      "API",
      `Cập nhật Presence: state=${state}, status=${finalStatus}`,
    );
    try {
      const res = await fetch(
        `${host}/api/chatd/1.0/users/${userUuid}/presences`,
        {
          method: "PUT",
          headers: {
            "X-Auth-Token": token,
            "Content-Type": "application/json",
          },
          signal: AbortSignal.timeout(3000),
          body: JSON.stringify({
            state,
            status: finalStatus,
          }),
        },
      );
      // Chỉ sử dụng response HTTP thành công; mã lỗi đi qua nhánh xử lý thất bại thay vì báo thành
      // công giả.
      if (res.ok) {
        logger.success(
          "API",
          `Đã đồng bộ Presence "${state}" lên máy chủ tổng đài`,
        );
      }
      return res.ok;
    } catch (err) {
      logger.warn(
        "API",
        "Không thể cập nhật presence lên máy chủ tổng đài:",
        err,
      );
      return false;
    }
  }

  /**
   * Khôi phục session SDK qua gate có timeout và kiểm tra context, không chạy validateToken song
   * song với login cũ.
   */
  validateSdkSession(token, refreshToken, context) {
    /** Khởi tạo cấu hình host/clientId SDK trước khi xác minh lại token đã lưu. */
    const initializeSdk = () => this.initializeAuthentication();
    /** Gửi token và refresh token cho Wazo Auth SDK kiểm tra tính hợp lệ. */
    const requestSdkValidation = () =>
      this.sdk.Auth.validateToken(token, refreshToken);
    /** Giữ refresh token đã cấp nếu phản hồi xác minh của SDK chỉ trả access token. */
    function keepIssuedRefreshToken(session) {
      assertSessionContext(context);
      if (session && !session.refreshToken && refreshToken)
        session.refreshToken = refreshToken;
      return session;
    }
    return this.sdkAuthentication
      .authenticate({
        context,
        initialize: initializeSdk,
        request: requestSdkValidation,
      })
      .then(keepIssuedRefreshToken);
  }

  /** Đọc JSON hồ sơ an toàn theo từng URL; chỉ giữ lỗi hủy/đổi phiên để tránh dùng dữ liệu cũ. */
  async _fetchOptionalProfileJson(url, token, context, request) {
    const isSameOrigin = url.startsWith("/");
    try {
      const response = await request(url, {
        ...(isSameOrigin ? { credentials: "same-origin" } : {}),
        headers: { "X-Auth-Token": token, Accept: "application/json" },
        signal: AbortSignal.timeout(4000),
      });
      if (!response.ok) return null;
      return await response.json();
    } catch (error) {
      if (
        error?.name === "StaleSessionError" ||
        !isSessionContextCurrent(context)
      )
        throw error;
      return null;
    }
  }

  /** Bổ sung email khi Confd users/{uuid} thiếu trường email hoặc chặn quyền đọc của user thường. */
  async _resolveMissingProfileEmail(userUuid, context, request) {
    if (!userUuid) return "";
    const host = this.getHostUrl();
    const uuid = encodeURIComponent(userUuid);
    const fallbackUrls = [
      `${host}/api/confd/1.1/users/me`,
      `${host}/api/auth/0.1/users/${uuid}`,
      `/api/directory/members?ids=${uuid}`,
    ];
    for (const url of fallbackUrls) {
      const token = this.getToken();
      if (
        !token ||
        !this.isAuthenticated() ||
        !isSessionContextCurrent(context)
      )
        return "";
      const data = await this._fetchOptionalProfileJson(
        url,
        token,
        context,
        request,
      );
      const record = Array.isArray(data?.items) ? data.items[0] : data;
      const resolved = extractProfileEmail(record);
      if (resolved) return resolved;
    }
    return "";
  }

  /** Nạp bổ sung email cho avatar tài khoản sau khi vào màn hình gọi mà không chặn bước đăng nhập. */
  async ensureProfileEmail() {
    if (!this.isAuthenticated()) return "";
    if (userSessionState.email) return userSessionState.email;
    const context = captureSessionContext();
    const targetUuid = this.getCurrentUserUuid();
    if (!targetUuid || this.pendingProfileEmailUuid !== targetUuid) {
      return userSessionState.email || "";
    }
    if (this.profileEmailLookupPromise)
      return await this.profileEmailLookupPromise;

    const service = this;
    /** Kiểm tra lần lượt các nguồn email dự phòng và chỉ ghi state nếu phiên gốc còn hiệu lực. */
    const lookupPromise = (async () => {
      try {
        const request = createSessionFetch(context);
        const resolved = await service._resolveMissingProfileEmail(
          targetUuid,
          context,
          request,
        );
        if (
          !isSessionContextCurrent(context) ||
          !service.isAuthenticated() ||
          service.getCurrentUserUuid() !== targetUuid
        ) {
          return "";
        }
        service.pendingProfileEmailUuid = "";
        if (resolved && !userSessionState.email) {
          userSessionState.email = resolved;
        }
        return userSessionState.email || resolved || "";
      } catch (error) {
        if (
          error?.name === "StaleSessionError" ||
          !isSessionContextCurrent(context)
        )
          return "";
        return "";
      } finally {
        if (service.profileEmailLookupPromise === lookupPromise) {
          service.profileEmailLookupPromise = null;
        }
      }
    })();

    this.profileEmailLookupPromise = lookupPromise;
    return await lookupPromise;
  }

  /** Hoàn thiện và commit hồ sơ ở tầng auth sau khi nhận phiên Wazo. */
  async synchronizeUserProfile(session, username = "") {
    const context = captureSessionContext(),
      request = createSessionFetch(context);
    let confdUser = {};
    try {
      const response = await request(
        this.getHostUrl() +
          "/api/confd/1.1/users/" +
          encodeURIComponent(session.uuid),
        {
          headers: { "X-Auth-Token": this.getToken() },
          signal: AbortSignal.timeout(5000),
        },
      );
      // Chỉ sử dụng response HTTP thành công; mã lỗi đi qua nhánh xử lý thất bại thay vì báo thành
      // công giả.
      if (response.ok) confdUser = await response.json();
    } catch (error) {
      // Chỉ tác vụ/callback còn thuộc đúng phiên và đúng thế hệ được dùng kết quả; bỏ dữ liệu đến
      // muộn sau hủy/đổi phiên.
      if (!isSessionContextCurrent(context)) throw error;
      logger.warn("AUTH", "Chưa lấy được hồ sơ mở rộng; dùng hồ sơ SDK.");
    }
    assertSessionContext(context);
    const profile = mapUserProfile(session, confdUser, username);
    const directoryDepartment = String(
      confdUser?.description || profile.department || "",
    ).trim();
    if (this.singleIdProfile) {
      profile.displayName = this.singleIdProfile.name || profile.displayName;
      profile.department =
        this.singleIdProfile.department || profile.department;
      profile.email = this.singleIdProfile.email || profile.email;
    }
    profile.directoryDepartment = directoryDepartment;
    this.pendingProfileEmailUuid =
      !profile.email && session?.uuid ? session.uuid : "";
    this._persistUserProfile(profile);
    return profile;
  }
}
