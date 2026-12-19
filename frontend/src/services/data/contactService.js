import { localizedError, t } from '@/i18n/index.js'
import {
  formatDirectorySearchNotice,
  localizeDepartmentResult,
} from '../../utils/directorySearch.js'
import { isWazoUserUuid, mapDirectoryContacts } from '../../utils/contactMapper.js'
import { normalizeExtension } from '../../utils/callPolicy.js'
import {
  captureSessionContext,
  assertSessionContext,
  isSessionContextCurrent,
  createSessionFetch,
} from '../auth/sessionScope.js'
import { logger } from '../common/loggerService.js'
import { reactive } from 'vue'
import { requestSmartCall } from '../common/smartCallApi.js'

/** Kích thước mỗi lô truy vấn danh bạ/presence của Wazo để tránh request quá lớn. */
const DIRECTORY_PAGE_SIZE = 30
const DIRECTORY_MEMBER_BATCH_SIZE = 100
const LOOKUP_MAX_RESULTS = 100
const IDENTITY_CACHE_LIMIT = 600
const RECENT_CONTACTS_LIMIT = 10
const PRESENCE_FRESH_MS = 15000
const LINE_PRESENCE_STATES = new Set([
  'available',
  'unavailable',
  'talking',
  'holding',
  'ringing',
  'progressing',
])
const USER_PRESENCE_STATES = new Set([
  'available',
  'unavailable',
  'online',
  'offline',
  'away',
  'invisible',
])

/** Giữ metadata tối thiểu của mục gần đây, không lưu presence lên bộ nhớ trình duyệt. */
function serializeRecentContact({
  uuid,
  name,
  nameIsFallback,
  number,
  dept,
  source,
  rawId,
  directorySourceUuid,
}) {
  return {
    uuid,
    name: nameIsFallback ? '' : name,
    number,
    dept,
    source,
    rawId,
    directorySourceUuid,
  }
}

/** Trích xuất các trạng thái đường dây SIP hợp lệ từ bản ghi presence của Chatd. */
function extractLinePresenceStates(presence) {
  const rawLines = Array.isArray(presence?.lines) ? presence.lines : []
  const states = rawLines
    .map((line) => line?.state)
    .filter((state) => LINE_PRESENCE_STATES.has(state))
  if (!states.length && LINE_PRESENCE_STATES.has(presence?.line_state)) {
    states.push(presence.line_state)
  }
  return states
}

/** Xác nhận payload có dữ liệu trạng thái, vì UUID hoặc thông điệp riêng lẻ chưa đủ. */
function hasPresenceState(record) {
  return Boolean(
    record &&
    (USER_PRESENCE_STATES.has(record.state) ||
      typeof record.connected === 'boolean' ||
      extractLinePresenceStates(record).length > 0),
  )
}

/** Dọn các khóa yêu thích lưu cục bộ từ phiên bản cũ để đồng bộ 100% theo Dird API. */
function clearLegacyFavoriteStorage() {
  try {
    if (typeof localStorage === 'undefined') return
    for (const key of Object.keys(localStorage)) {
      if (key.startsWith('smartcall_favorites_')) {
        localStorage.removeItem(key)
      }
    }
  } catch (error) {
    logger.warn('API', 'Không thể dọn khóa yêu thích cũ trong localStorage:', error.message)
  }
}

/** Kiểm tra phần tử nguồn Dird có thuộc backend wazo hợp lệ hay không. */
function isWazoDirectorySource(item) {
  return Boolean(item?.uuid && (!item.backend || item.backend === 'wazo'))
}

/** Chuẩn hóa danh sách Yêu thích và giữ trống nguồn nếu tổng đài thiếu trường này. */
function mapFavoriteContacts(data) {
  return mapDirectoryContacts(Array.isArray(data) ? { items: data } : data, { defaultSource: '' })
}

/** Cho nhiều caller dùng chung một request nền đang bay và chỉ abort HTTP khi mọi caller đều hủy. */
function subscribeSharedRequest(entry, clearEntry, signal) {
  signal?.throwIfAborted()
  entry.subscribers += 1
  let detached = false
  let handleCallerAbort

  /** Giảm số caller đang chờ và hủy request nền nếu không còn nơi nào đợi kết quả. */
  function detach(abortedByCaller) {
    if (detached) return
    detached = true
    signal?.removeEventListener('abort', handleCallerAbort)
    entry.subscribers = Math.max(0, entry.subscribers - 1)
    if (abortedByCaller && entry.subscribers === 0 && !entry.settled) {
      clearEntry()
      entry.controller.abort()
    }
  }

  if (!signal) {
    return entry.promise.finally(() => detach(false))
  }

  return new Promise((resolve, reject) => {
    /** Từ chối riêng caller đã hủy trước khi giải phóng request nền nếu hết caller. */
    handleCallerAbort = function onCallerAbort() {
      detach(true)
      reject(signal.reason || new DOMException(t('logic.common.operationCanceled'), 'AbortError'))
    }
    signal.addEventListener('abort', handleCallerAbort, { once: true })
    entry.promise.then(
      (value) => {
        detach(false)
        resolve(value)
      },
      (error) => {
        detach(false)
        reject(error)
      },
    )
  })
}

/** Sở hữu danh bạ, trạng thái presence và danh sách yêu thích của phiên hiện tại. */
export class ContactService {
  /** Đọc/cập nhật bản đồ presence reactive theo UUID để trạng thái liên hệ tự cập nhật. */
  get presences() {
    return this.state.presences
  }

  /**
   * Gán giá trị mới vào state presences để các nơi đang theo dõi cùng nhận thay đổi; bản thân
   * setter không ghi dữ liệu lên server.
   */
  set presences(value) {
    this.state.presences = value
  }

  /** Đọc/cập nhật tập ID yêu thích được xác nhận từ Dird trong phiên hiện tại. */
  get favoriteIds() {
    return this.state.favoriteIds
  }

  /**
   * Gán giá trị mới vào state favoriteIds để các nơi đang theo dõi cùng nhận thay đổi; bản thân
   * setter không ghi dữ liệu lên server.
   */
  set favoriteIds(value) {
    this.state.favoriteIds = value
  }

  /** Tạo state danh bạ/presence/favorite cùng cơ chế gộp request trong phiên hiện tại. */
  constructor({ authService }) {
    Object.assign(this, { authService })
    this.state = reactive({
      identities: new Map(),
      presences: {},
      presenceCheckedAt: {},
      favoriteIds: [],
      recentRevision: 0,
    })
    this.pendingFavorites = new Map()
    this.pendingLookups = new Map()
    this.pendingPresence = new Map()
    this.pendingUuidBatches = new Map()
    this.hydratedMemberUuids = new Set()
    this.directorySource = null
    this.pendingSource = null
    this.extensionChecks = new Map()
    this.presenceRevisions = new Map()
    this.presenceStatusTimes = new WeakMap()
    this.favoritesCache = null
    this.pendingFavoritesRead = null
    this.favoritesMutationVersion = 0
    this.presences = {}
    this.favoriteIds = []
    this.defaultSourceName = 'wazo_user'

    clearLegacyFavoriteStorage()
  }

  /** Gửi GET Dird bằng token người dùng; lỗi quyền, nguồn và kết nối phải phân biệt với trang rỗng. */
  async requestDirectory(path, params, context, signal) {
    const fetch = createSessionFetch(context)
    const token = this.authService.getToken()
    if (!token) throw localizedError('logic.directory.sessionInvalid')
    const timeout = AbortSignal.timeout(5000)
    const query = new URLSearchParams(params)
    const response = await fetch(
      this.authService.getHostUrl() + '/api/dird/0.1' + path + '?' + query,
      {
        headers: { 'X-Auth-Token': token, Accept: 'application/json' },
        cache: 'no-store',
        signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
      },
    )
    if (!response.ok) {
      const error =
        response.status === 403
          ? localizedError('logic.directory.sourceForbidden')
          : localizedError('logic.directory.sourceHttpError', { status: response.status })
      throw Object.assign(error, { status: response.status })
    }
    return response.json()
  }

  /** Chọn nguồn nhân viên được profile công bố và gộp yêu cầu lấy nguồn trong cùng phiên. */
  async getDirectorySource(context) {
    if (this.directorySource) return this.directorySource
    if (this.pendingSource) return this.pendingSource

    const service = this
    /** Chỉ dùng nguồn đã định cấu hình, nguồn nội bộ chuẩn hoặc nguồn duy nhất của profile. */
    async function loadSource() {
      const data = await service.requestDirectory(
        '/directories/default/sources',
        { backend: 'wazo' },
        context,
      )
      const sources = Array.isArray(data?.items) ? data.items.filter(isWazoDirectorySource) : []
      const source =
        sources.find((item) => item.name === 'wazo_user') ||
        (sources.length === 1 ? sources[0] : null)
      if (!source) throw localizedError('logic.directory.sourceMissing')
      assertSessionContext(context)
      service.directorySource = source
      return source
    }

    const pending = loadSource()
    this.pendingSource = pending
    try {
      return await pending
    } finally {
      if (this.pendingSource === pending) this.pendingSource = null
    }
  }

  /** Đọc trang trực tiếp từ nguồn Wazo và phát hiện phản hồi vượt quá hợp đồng phân trang. */
  async readDirectoryPage(params, context, signal, sourceOverride) {
    const source = sourceOverride || (await this.getDirectorySource(context))
    let data
    try {
      data = await this.requestDirectory(
        '/backends/wazo/sources/' + encodeURIComponent(source.uuid) + '/contacts',
        params,
        context,
        signal,
      )
    } catch (error) {
      if (error.status === 404 && this.directorySource === source) this.directorySource = null
      throw error
    }
    const contacts = mapDirectoryContacts(data, {
      favoriteIds: this.favoriteIds,
      defaultSource: source.name || 'wazo_user',
    })
    if (!contacts || contacts.length > Number(params.limit))
      throw localizedError('logic.directory.invalidSourcePage')
    assertSessionContext(context)
    return { contacts, filtered: Number.isInteger(data.filtered) ? data.filtered : null }
  }

  /** Nhớ định danh đã thấy để màn gọi và lịch sử tìm độc lập với danh sách đang hiển thị. */
  rememberDirectoryContacts(contacts) {
    const remembered = []
    for (const contact of contacts) {
      if (!contact.uuid) {
        remembered.push({ ...contact, ...this.directoryContactStatus() })
        continue
      }
      const cache = this.state.identities
      const observedAt = this.state.presenceCheckedAt[contact.uuid]
      const cached = cache.get(contact.uuid)
      if (cached && !contact.dept && !contact.departmentState) {
        contact.dept = cached.dept
        contact.description = cached.description
      }
      // Lookup thường không có trạng thái bộ phận. Giữ kết luận của snapshot đã xác minh.
      if (!contact.departmentState && cached?.departmentState && !contact.dept)
        contact.departmentState = cached.departmentState
      // Lookup máy lẻ không trả UUID nguồn danh bạ. Giữ nguồn đã xác minh của cùng user
      // để Object.assign không ghi đè nguồn SQL bằng chuỗi rỗng hoặc tên nguồn mặc định.
      if (!contact.directorySourceUuid && cached?.directorySourceUuid) {
        contact.directorySourceUuid = cached.directorySourceUuid
        contact.source = cached.source
      }
      // Giữ lại email và employeeId đã biết của cùng UUID khi lượt tra danh bạ/lookup mới thiếu.
      if (cached && !contact.email && cached.email) {
        contact.email = cached.email
      }
      if (cached && !contact.employeeId && cached.employeeId) {
        contact.employeeId = cached.employeeId
      }
      // Kết quả SQL mới lại dùng UUID làm rawId. Giữ cặp Dird đã xác minh trong đúng nguồn
      // để lần thêm/bỏ sao kế tiếp vẫn trỏ vào cùng một liên hệ.
      const favoriteEntry =
        contact.directorySourceUuid && contact.directorySourceUuid === cached?.directorySourceUuid
          ? cached.dirdFavoriteEntry
          : null
      contact.dirdFavoriteEntry = favoriteEntry
      if (favoriteEntry) {
        contact.rawId = favoriteEntry.id
        contact.source = favoriteEntry.source
        contact.isFavorite ||= this.favoriteIds.includes(favoriteEntry.id)
      }
      const identity =
        cached && normalizeExtension(cached.number) === normalizeExtension(contact.number)
          ? Object.assign(cached, contact)
          : contact
      Object.assign(identity, this.directoryContactStatus(contact.uuid, observedAt))
      cache.delete(contact.uuid)
      cache.set(contact.uuid, identity)
      remembered.push(cache.get(contact.uuid))
      if (cache.size > IDENTITY_CACHE_LIMIT) {
        const oldest = cache.keys().next().value
        cache.delete(oldest)
        delete this.presences[oldest]
        delete this.state.presenceCheckedAt[oldest]
        this.presenceRevisions.delete(oldest)
      }
    }
    return remembered
  }

  /** Tra UUID của thành viên nhóm từ nguồn đã được cấp quyền, không phụ thuộc trang đang mở. */
  async getSavedGroupMembers(ids) {
    if (!ids.length) return []
    const context = captureSessionContext()
    const contacts = await this.readPublishedMembers(ids, context)
    assertSessionContext(context)
    return this.rememberDirectoryContacts(contacts)
  }

  /** Đọc các UUID/entry ID từ backend; chỉ bắt buộc phân giải nguồn Dird trước khi cần tra entry_ids. */
  async readPublishedMembers(ids, context, signal, entryIds = [], favoriteSource = null) {
    const token = this.authService.getToken()
    // Thiếu token thì dừng trước khi gọi server; không gửi request bằng credential rỗng.
    if (!token) throw localizedError('logic.directory.sessionInvalid')
    // Yêu thích tra trong nguồn gốc của danh sách. Tra UUID thông thường để backend chọn mặc định.
    const resolvedSource =
      favoriteSource || (entryIds.length ? await this.getDirectorySource(context) : null)
    assertSessionContext(context)
    signal?.throwIfAborted()
    const defaultSource = resolvedSource?.name || 'wazo_user'
    const params = new URLSearchParams()
    if (resolvedSource) params.set('source', resolvedSource.uuid)
    for (const id of ids) params.append('ids', id)
    for (const id of entryIds) params.append('entry_ids', id)
    const data = await requestSmartCall('directory/members?' + params, token, { signal })
    assertSessionContext(context)
    signal?.throwIfAborted()
    const mapped = mapDirectoryContacts(data, {
      favoriteIds: this.favoriteIds,
      defaultSource,
    })
    if (!mapped) throw localizedError('logic.directory.contactsUnreadable')
    const requested = new Set(ids)
    const entries = new Set(entryIds)

    /** Giữ lại đúng các liên hệ khớp UUID hoặc entry ID đã yêu cầu từ nguồn. */
    function isRequestedMember(contact) {
      return requested.has(contact.uuid) || entries.has(contact.rawId)
    }

    return mapped.filter(isRequestedMember)
  }

  /** Đọc nhanh danh sách Yêu thích đang giữ trong phiên để đổi tab không chớp loading. */
  peekDirectoryContacts(query) {
    if (query?.tab !== 'favorites' || !this.favoritesCache) return null
    const cache = this.favoritesCache
    return {
      contacts: cache.contacts,
      /** Đọc bản dịch hiện tại của cảnh báo trong cache Yêu thích. */
      get notice() {
        return cache.notice
      },
      fresh: false,
    }
  }

  /** Tải kết quả tìm chung, tìm theo trường riêng hoặc xem một bộ phận đã chọn. */
  async listPublishedContacts({ field, term = '', department = '', refresh = false, signal }) {
    const context = captureSessionContext()
    signal?.throwIfAborted()
    // Backend thống nhất nguồn mặc định với tra theo UUID, kể cả khi đã mở Yêu thích.
    const params = new URLSearchParams({ term, department })
    if (field) params.set('field', field)
    else params.set('limit', '50')
    if (refresh) params.set('refresh', 'true')
    let data
    try {
      data = await requestSmartCall('directory/contacts?' + params, this.authService.getToken(), {
        signal,
      })
    } catch (error) {
      // Giữ mã lỗi backend nếu có. Phản hồi 403 cũ cần ngữ cảnh truy vấn theo bộ phận.
      if (field !== 'department' || error.status !== 403 || error.code) throw error
      const deniedError = localizedError(
        'logic.directory.departmentAccessDenied',
        {},
        { cause: error },
      )
      throw Object.assign(deniedError, { status: error.status, details: error.details })
    }
    assertSessionContext(context)
    signal?.throwIfAborted()
    const contacts = mapDirectoryContacts(data, {
      favoriteIds: this.favoriteIds,
    })
    if (!contacts) throw localizedError('logic.directory.invalidDirectory')
    return {
      contacts: this.rememberDirectoryContacts(contacts),
      /** Dịch cảnh báo khi giao diện đọc, kể cả sau khi người dùng đổi ngôn ngữ. */
      get notice() {
        return formatDirectorySearchNotice(data, contacts.length)
      },
    }
  }

  /** Lấy bộ phận từ toàn nguồn đã cấp quyền; mỗi lượt dùng signal riêng để đổi tab nhanh không lỗi chéo. */
  async listDepartments(signal, refresh = false) {
    const context = captureSessionContext()
    signal?.throwIfAborted()
    const params = new URLSearchParams()
    if (refresh) params.set('refresh', 'true')
    const path = refresh ? 'directory/departments?' + params : 'directory/departments'
    const data = await requestSmartCall(path, this.authService.getToken(), { signal })
    assertSessionContext(context)
    return localizeDepartmentResult(data)
  }

  /** Đồng bộ các trường định danh vừa nạp vào cache Yêu thích đang hiển thị nếu cùng UUID. */
  _mergeContactFields(target, source) {
    if (!target || !source) return
    if (!target.uuid && source.uuid) target.uuid = source.uuid
    // Cập nhật lại tên chuẩn (Họ đệm + Tên) từ danh bạ/members để sửa chuỗi tên ngược của Wazo Dird Yêu thích.
    if (source.name && !source.nameIsFallback) {
      target.name = source.name
      target.nameIsFallback = false
    }
    if (!target.number && source.number) target.number = source.number
    if (!target.email && source.email) target.email = source.email
    if (!target.dept && source.dept) {
      target.dept = source.dept
      // Nếu nguồn mới đã bổ sung được bộ phận thì không giữ cờ empty cũ trên thẻ yêu thích.
      if (target.departmentState === 'empty') {
        target.departmentState = source.departmentState || 'confirmed'
      }
    }
    if (!target.description && source.description) target.description = source.description
    if (!target.departmentState && source.departmentState)
      target.departmentState = source.departmentState
    if (!target.employeeId && source.employeeId) target.employeeId = source.employeeId
    if (!target.directorySourceUuid && source.directorySourceUuid)
      target.directorySourceUuid = source.directorySourceUuid
  }

  /** Bổ sung định danh theo lô UUID đã được server cấp khi thiếu tên, email hoặc bộ phận. */
  async hydrateContactsByUuid(uuids) {
    const unique = [...new Set(uuids)].filter(Boolean)
    const context = captureSessionContext()
    const service = this

    /**
     * Giữ lại những UUID chưa có trong cache hoặc còn thiếu tên, email hay bộ phận và chưa
     * từng nạp từ /members trong phiên hiện tại.
     */
    function isMissingIdentity(uuid) {
      const cached = service.findContactByUuid(uuid)
      if (!cached) return true
      return (
        (!cached.name || cached.nameIsFallback || !cached.email || !cached.dept) &&
        !service.hydratedMemberUuids.has(uuid)
      )
    }

    for (let offset = 0; offset < unique.length; offset += DIRECTORY_PAGE_SIZE) {
      const batch = unique.slice(offset, offset + DIRECTORY_PAGE_SIZE)
      const missing = batch.filter(isMissingIdentity).sort()
      if (!missing.length) continue
      assertSessionContext(context)
      const key = missing.join(',')
      const existing = this.pendingUuidBatches.get(key)
      if (existing) {
        await existing
        continue
      }

      /** Chỉ ghi UUID thực sự yêu cầu qua backend /api/directory/members, không quét trang Wazo Dird. */
      async function hydrateBatch() {
        const contacts = await service.readPublishedMembers(missing, context)
        assertSessionContext(context)
        /** Chỉ nhận bản ghi có UUID nằm trong lô đang nạp. */
        function isInBatch(contact) {
          return missing.includes(contact.uuid)
        }
        const matched = contacts.filter(isInBatch)
        const remembered = service.rememberDirectoryContacts(matched)
        for (const id of missing) service.hydratedMemberUuids.add(id)
        if (service.favoritesCache?.contacts?.length) {
          const byUuid = new Map(remembered.map((item) => [item.uuid, item]))
          for (const fav of service.favoritesCache.contacts) {
            const updated = fav?.uuid && byUuid.get(fav.uuid)
            if (updated) service._mergeContactFields(fav, updated)
          }
        }
      }

      const pending = hydrateBatch()
      this.pendingUuidBatches.set(key, pending)
      try {
        await pending
      } finally {
        if (this.pendingUuidBatches.get(key) === pending) this.pendingUuidBatches.delete(key)
      }
    }
  }

  /** Xác minh một máy lẻ trong nguồn Wazo; chỉ công nhận kết quả duy nhất và đầy đủ. */
  async verifyDirectoryExtension(extension, context, expectedUuid) {
    const data = await this.requestDirectory(
      '/directories/lookup/default',
      { term: extension },
      context,
    )
    const contacts = mapDirectoryContacts(data)
    if (
      !contacts ||
      contacts.length > LOOKUP_MAX_RESULTS ||
      Number(data.filtered) > contacts.length
    )
      throw localizedError('logic.directory.extensionUnverified')
    const match = this.findUniqueExtension(contacts, extension)
    if (match?.uuid) return match

    // Profile Lookup có thể thiếu trường số hoặc UUID dù nguồn danh bạ vẫn xuất bản đầy đủ.
    // Đọc mới cùng nguồn người dùng được phép xem, chỉ gửi SIP khi tìm được đúng một UUID.
    const source = await this.readDirectoryPage(
      { search: extension, limit: LOOKUP_MAX_RESULTS, offset: 0 },
      context,
    )
    if (
      source.filtered > source.contacts.length ||
      (source.filtered === null && source.contacts.length === LOOKUP_MAX_RESULTS)
    )
      throw localizedError('logic.directory.extensionMatchesUnverified')
    const directoryMatch = this.findUniqueExtension(source.contacts, extension)
    if (directoryMatch || !isWazoUserUuid(expectedUuid)) return directoryMatch

    // Một số nguồn không lập chỉ mục máy lẻ trong search. Với thẻ đã chọn, đọc trực tiếp UUID
    // và kiểm tra số hiện tại để không gọi vào máy lẻ cũ nếu tài khoản đã đổi số.
    const byUuid = await this.readDirectoryPage(
      { uuid: expectedUuid, limit: 2, offset: 0 },
      context,
    )
    if (byUuid.contacts.length !== 1 || byUuid.contacts[0].uuid !== expectedUuid) return null
    return this.findUniqueExtension(byUuid.contacts, extension)
  }

  /** Chỉ chấp nhận số trùng toàn bộ và từ chối nếu có nhiều định danh cho cùng số. */
  findUniqueExtension(contacts, extension) {
    const matches = new Map()
    for (const contact of contacts) {
      if (normalizeExtension(contact.number) === extension)
        matches.set(contact.uuid || contact.rawId || contact.source, contact)
    }
    if (matches.size > 1) throw localizedError('logic.directory.ambiguousExtension')
    return matches.values().next().value || null
  }

  /** Giữ trạng thái nội bộ chưa xác minh khi dữ liệu kết nối còn thiếu hoặc hết hạn. */
  directoryContactStatus(uuid, observedAt = this.state.presenceCheckedAt[uuid]) {
    const presence = this.presences[uuid]
    if (
      observedAt === undefined ||
      Date.now() - observedAt >= PRESENCE_FRESH_MS ||
      !hasPresenceState(presence) ||
      presence.state === 'invisible'
    )
      return { status: 'unknown', statusLabel: t('logic.presence.unknown') }
    const status = this.statusOf(uuid)
    return { status: status.key, statusLabel: status.label }
  }

  /** Xác minh UUID của mục Yêu thích nội bộ, kể cả khi Dird vẫn trả đủ hồ sơ và máy lẻ cũ. */
  async verifyFavoriteContacts(contacts, context, signal) {
    const userIds = new Set()
    for (const contact of contacts) {
      if (isWazoUserUuid(contact.uuid) && contact.source !== 'personal') userIds.add(contact.uuid)
    }
    if (!userIds.size) return contacts

    const uuids = [...userIds]
    const membersByUuid = new Map()
    try {
      for (let offset = 0; offset < uuids.length; offset += DIRECTORY_MEMBER_BATCH_SIZE) {
        const batch = uuids.slice(offset, offset + DIRECTORY_MEMBER_BATCH_SIZE)
        const members = await this.readPublishedMembers(batch, context, signal)
        for (const member of members) membersByUuid.set(member.uuid, member)
      }
    } catch {
      assertSessionContext(context)
      signal?.throwIfAborted()
      // Giữ kết quả đang hiển thị để mục đã gỡ không xuất hiện lại khi danh bạ tạm lỗi.
      return this.favoritesCache?.contacts || contacts
    }

    const verified = []
    for (const contact of contacts) {
      // Chỉ áp dụng kết quả cho hồ sơ nội bộ đã hỏi. Mục cá nhân và mục Dird không có UUID giữ nguyên.
      if (!userIds.has(contact.uuid) || contact.source === 'personal') {
        verified.push(contact)
        continue
      }
      const member = membersByUuid.get(contact.uuid)
      const extension = normalizeExtension(member?.number)
      if (!extension) continue
      if (normalizeExtension(contact.number) !== extension) {
        this._mergeContactFields(contact, member)
        contact.number = member.number
      }
      verified.push(contact)
    }
    return verified
  }

  /** Bổ sung máy lẻ cho mục Dird cũ chỉ có ID nguồn. Các UUID đã dùng lượt xác minh riêng. */
  async loadFavoriteNumbers(contacts, context, signal) {
    /** Chỉ tra lại mục có ID nguồn và chưa có UUID hoặc máy lẻ để xác minh. */
    function isMissingFavoriteNumber(contact) {
      return !contact.number && contact.rawId && !isWazoUserUuid(contact.uuid)
    }

    const missing = contacts.filter(isMissingFavoriteNumber)
    if (!missing.length) return
    try {
      const source = await this.getDirectorySource(context)
      const updates = new Map()
      for (let offset = 0; offset < missing.length; offset += DIRECTORY_PAGE_SIZE) {
        const batch = missing.slice(offset, offset + DIRECTORY_PAGE_SIZE)
        const entryIds = new Set()
        for (const contact of batch) {
          // ID cục bộ có thể trùng giữa hai nguồn. Chỉ ghép nếu mục yêu thích thuộc đúng nguồn.
          if (contact.source === source.name || contact.source === source.uuid)
            entryIds.add(contact.rawId)
        }
        if (!entryIds.size) continue
        const members = await this.readPublishedMembers([], context, signal, [...entryIds], source)
        for (const contact of batch) {
          /** Đối chiếu thành viên đọc từ nguồn với đúng liên hệ yêu thích hiện tại. */
          function matchesCurrentFavorite(member) {
            return (
              (contact.source === source.name || contact.source === source.uuid) &&
              member.rawId === contact.rawId
            )
          }
          const matches = members.filter(matchesCurrentFavorite)
          if (matches.length === 1 && matches[0].number) updates.set(contact, matches[0])
        }
      }
      assertSessionContext(context)
      signal?.throwIfAborted()
      for (const [contact, member] of updates) {
        this._mergeContactFields(contact, member)
        if (member.uuid) this.hydratedMemberUuids.add(member.uuid)
      }
    } catch {
      assertSessionContext(context)
      signal?.throwIfAborted()
      // Nếu nguồn từ chối hoặc tạm lỗi, giữ dữ liệu do API Yêu thích trả và báo thiếu máy lẻ.
      return
    }
  }

  /** Cho một caller bám vào lượt đọc Yêu thích chung và tự dọn khi mọi caller đều hủy. */
  _subscribeFavoritesEntry(entry, signal) {
    const service = this
    return subscribeSharedRequest(
      entry,
      () => {
        if (service.pendingFavoritesRead === entry) service.pendingFavoritesRead = null
      },
      signal,
    )
  }

  /** Tạo lượt đọc Yêu thích mới dùng chung cho các caller hiện tại và đồng bộ lại 1 lần sau mutation. */
  _createFavoritesReadEntry(context, allowFallback = true) {
    const service = this
    const controller = new AbortController()
    const mutationVersion = this.favoritesMutationVersion
    const entry = { controller, subscribers: 0, settled: false, mutationVersion, promise: null }
    this.pendingFavoritesRead = entry

    /** Chuyển caller sang lượt mới khi thao tác dấu sao hoặc lượt đọc khác đã thay thế dữ liệu này. */
    function followLatestRead() {
      const latest = service.pendingFavoritesRead
      const mutationChanged = service.favoritesMutationVersion !== mutationVersion
      if (latest === entry && !mutationChanged) return null
      if (
        latest &&
        latest !== entry &&
        !latest.settled &&
        !latest.controller.signal.aborted &&
        latest.mutationVersion === service.favoritesMutationVersion
      ) {
        return service._subscribeFavoritesEntry(latest, controller.signal)
      }
      if (!mutationChanged && service.favoritesCache) return service.favoritesCache
      if (!mutationChanged && !allowFallback) return null
      const fallbackEntry = service._createFavoritesReadEntry(context, mutationChanged)
      return service._subscribeFavoritesEntry(fallbackEntry, controller.signal)
    }

    /** Đọc danh sách Yêu thích từ Wazo và chỉ ghi cache khi chưa bị thay thế bởi lượt hoặc mutation mới hơn. */
    async function runFavoritesRead() {
      try {
        let data
        try {
          data = await service.requestDirectory(
            '/directories/favorites/default',
            {},
            context,
            controller.signal,
          )
        } catch (error) {
          if (error?.status === 401 || error?.status === 403) {
            service.favoritesCache = null
            service.state.favoriteIds = []
          }
          throw error
        }
        // Bỏ qua lượt xác minh UUID nếu phản hồi Dird đã cũ trước khi bắt đầu.
        const newerRead = followLatestRead()
        if (newerRead) return await newerRead
        const favoritesFromDird = mapFavoriteContacts(data)
        if (!favoritesFromDird) throw localizedError('logic.favorites.invalidList')
        const contacts = await service.verifyFavoriteContacts(
          favoritesFromDird,
          context,
          controller.signal,
        )
        await service.loadFavoriteNumbers(contacts, context, controller.signal)
        assertSessionContext(context)
        controller.signal.throwIfAborted()

        // Thao tác dấu sao vẫn có thể hoàn thành trong lúc chờ /members.
        const latestRead = followLatestRead()
        if (latestRead) return await latestRead

        for (const contact of contacts) contact.isFavorite = true
        service.state.favoriteIds = [
          ...new Set(contacts.flatMap((contact) => [contact.rawId, contact.uuid]).filter(Boolean)),
        ]

        /** Giữ thẻ thiếu số trong Yêu thích mà không ghi đè định danh đầy đủ đã đọc từ Dird. */
        function rememberFavorite(contact) {
          const cached = contact.uuid ? service.findContactByUuid(contact.uuid) : null
          // Wazo Dird Yêu thích thường trả name đảo chiều (firstname + lastname); ưu tiên giữ lại
          // tên chuẩn đã có trong cache cùng UUID & số máy lẻ trước khi làm mới từ /members.
          if (
            cached?.name &&
            !cached.nameIsFallback &&
            normalizeExtension(cached.number) === normalizeExtension(contact.number)
          ) {
            contact.name = cached.name
            contact.nameIsFallback = false
          }
          if (contact.number) return reactive(service.rememberDirectoryContacts([contact])[0])
          const email = contact.email || cached?.email || ''
          return reactive({ ...contact, email, ...service.directoryContactStatus(contact.uuid) })
        }

        const favorites = contacts.map(rememberFavorite)
        const hasMissingExtensions = favorites.some((contact) => !contact.number)
        service.favoritesCache = {
          contacts: favorites,
          /** Dịch cảnh báo số máy lẻ thiếu mà không tải lại cache Yêu thích. */
          get notice() {
            return hasMissingExtensions ? t('logic.favorites.missingExtensions') : ''
          },
        }
        return service.favoritesCache
      } finally {
        entry.settled = true
        if (service.pendingFavoritesRead === entry) service.pendingFavoritesRead = null
      }
    }

    entry.promise = runFavoritesRead()
    // Tránh unhandledRejection nếu toàn bộ caller hủy trước khi HTTP nền kết thúc.
    entry.promise.catch(() => {})
    return entry
  }

  /** Tải toàn bộ mục Yêu thích do Wazo trả (gộp request đọc trùng, đồng bộ đúng 1 lượt sau thao tác sao). */
  async listFavorites({ refresh = false, signal } = {}) {
    signal?.throwIfAborted()
    const activePending =
      !refresh &&
      this.pendingFavoritesRead &&
      !this.pendingFavoritesRead.settled &&
      !this.pendingFavoritesRead.controller.signal.aborted &&
      this.pendingFavoritesRead.mutationVersion === this.favoritesMutationVersion
        ? this.pendingFavoritesRead
        : null
    if (activePending) {
      return this._subscribeFavoritesEntry(activePending, signal)
    }

    const context = captureSessionContext()
    return this._subscribeFavoritesEntry(this._createFavoritesReadEntry(context), signal)
  }

  /** Tạo khóa gần đây theo máy chủ và UUID của tài khoản đã đăng nhập. */
  recentDirectoryKey() {
    const userUuid = this.authService.getCurrentUserUuid()
    const tenant =
      this.authService.session?.tenantUuid || this.authService.session?.tenant_uuid || ''
    if (!userUuid) return ''
    return (
      'smartcall_directory_recent:' +
      JSON.stringify([this.authService.getHostUrl(), tenant, userUuid])
    )
  }

  /** Đọc danh sách thô theo tài khoản để xác minh UUID trước khi dùng dữ liệu cache. */
  readRecentEntries(key) {
    if (!key) return []

    /** Giữ mục có định danh và máy lẻ, bỏ dữ liệu hỏng từ bộ nhớ trình duyệt. */
    function isRecentEntry(item) {
      return Boolean(item?.uuid && typeof item.number === 'string' && item.number.trim())
    }

    try {
      const items = JSON.parse(localStorage.getItem(key) || '[]')
      return Array.isArray(items) ? items.slice(0, RECENT_CONTACTS_LIMIT).filter(isRecentEntry) : []
    } catch {
      return []
    }
  }

  /** Chỉ đọc metadata gần đây của tài khoản hiện tại và gắn presence từ cache trong phiên. */
  getRecentContacts() {
    const key = this.recentDirectoryKey()
    // Đọc revision để Vue làm mới danh sách sau khi người dùng chọn hoặc xóa.
    if (!key || this.state.recentRevision < 0) return []
    const service = this

    /** Gắn định danh, trạng thái hiện diện và dấu sao mới nhất vào mục gần đây đã lưu. */
    function hydrateRecentEntry(item) {
      const cached = service.findContactByUuid(item.uuid)
      const isFavorite = service.isFavorite(item.uuid)
      if (cached) {
        // Danh sách đã tải có thể xác nhận dấu sao dù mục yêu thích thiếu máy lẻ để hợp nhất hồ sơ.
        if (service.favoritesCache && cached.isFavorite !== isFavorite)
          return { ...cached, isFavorite }
        return cached
      }
      return {
        ...item,
        id: item.uuid,
        name: item.name || t('logic.common.anonymous'),
        nameIsFallback: !item.name,
        ...service.directoryContactStatus(item.uuid),
        isFavorite,
      }
    }

    return this.readRecentEntries(key).map(hydrateRecentEntry)
  }

  /** Xác minh tối đa 10 liên hệ theo UUID trong site hiện tại, chỉ gỡ mục nếu danh bạ đã trả kết quả hợp lệ. */
  async refreshRecentContacts(signal) {
    const key = this.recentDirectoryKey()
    const requested = new Map()
    for (const entry of this.readRecentEntries(key)) {
      if (isWazoUserUuid(entry.uuid)) requested.set(entry.uuid, entry.number)
    }
    if (!requested.size) return

    const context = captureSessionContext()
    const contacts = await this.readPublishedMembers([...requested.keys()], context, signal)
    // Không áp dụng kết quả cũ nếu phiên, host hoặc tenant đã đổi trong lúc chờ.
    if (signal?.aborted || !isSessionContextCurrent(context) || key !== this.recentDirectoryKey())
      return

    const byUuid = new Map()
    for (const contact of contacts) {
      if (normalizeExtension(contact.number)) byUuid.set(contact.uuid, contact)
    }
    const current = this.readRecentEntries(key)
    const updated = []
    for (const entry of current) {
      // Giữ mục được lưu hoặc đổi số sau khi lô xác minh bắt đầu, không làm mất thao tác mới.
      if (requested.get(entry.uuid) !== entry.number) {
        updated.push(entry)
        continue
      }
      const contact = byUuid.get(entry.uuid)
      if (contact) {
        const [identity] = this.rememberDirectoryContacts([contact])
        this.applyDirectoryPresence(identity)
        updated.push(serializeRecentContact(identity))
      }
    }
    if (JSON.stringify(current) !== JSON.stringify(updated)) this.saveRecentEntries(key, updated)
  }

  /** Nhớ người đã được chọn, không lưu từ khóa gõ dở hay trạng thái online trên máy. */
  rememberRecentContact(contact) {
    const key = this.recentDirectoryKey()
    if (!key || !contact?.uuid || !contact.number) return

    /** Loại bỏ bản ghi cũ của cùng UUID để đưa lần chọn mới nhất lên đầu. */
    function isOtherRecentContact(item) {
      return item.uuid !== contact.uuid
    }

    const remaining = this.getRecentContacts().filter(isOtherRecentContact)
    const items = [contact, ...remaining].slice(0, RECENT_CONTACTS_LIMIT)
    this.saveRecentEntries(key, items.map(serializeRecentContact))
  }

  /** Lưu danh sách của đúng phiên/scope và báo cho Vue đọc lại các thẻ gần đây. */
  saveRecentEntries(key, entries) {
    try {
      localStorage.setItem(key, JSON.stringify(entries))
      this.state.recentRevision++
    } catch {
      // Bộ nhớ trình duyệt có thể bị tắt; thao tác gọi vẫn tiếp tục.
    }
  }

  /** Xóa lịch sử gần đây của tài khoản hiện tại. */
  clearRecentContacts() {
    const key = this.recentDirectoryKey()
    if (!key) return
    try {
      localStorage.removeItem(key)
      this.state.recentRevision++
    } catch {
      // Chủ phiên có thể không cấp quyền dùng localStorage.
    }
  }

  /** Tìm liên hệ trong cache định danh theo object hoặc mã định danh id/uuid/rawId. */
  findKnownContactById(contactOrId) {
    if (!contactOrId) return null
    if (typeof contactOrId === 'object') return contactOrId
    const target = String(contactOrId)
    const direct = this.state.identities.get(target)
    if (direct) return direct
    for (const item of this.state.identities.values()) {
      if (item.id === target || item.uuid === target || item.rawId === target) return item
    }
    return null
  }

  /**
   * Gộp request trùng và chỉ cập nhật dấu sao khi Dird xác nhận trạng thái mong muốn.
   * Nguồn trả 404 có thể được thử lại theo định danh đã biết.
   */
  async toggleFavorite(contactOrId) {
    const contact = this.findKnownContactById(contactOrId)
    if (!contact) throw localizedError('logic.favorites.contactMissing')
    const id = String(contact.uuid || contact.rawId || contact.id || '')
    if (!id) throw localizedError('logic.favorites.contactIdMissing')
    if (this.pendingFavorites.has(id)) return this.pendingFavorites.get(id)
    const context = captureSessionContext(),
      desired = !contact.isFavorite
    const request = this.setContactFavorite(contact, desired, context)
    this.pendingFavorites.set(id, request)
    try {
      return await request
    } finally {
      if (this.pendingFavorites.get(id) === request) this.pendingFavorites.delete(id)
    }
  }

  /** Đọc trạng thái mới từ Dird sau 409, chỉ xác nhận khi có đủ dữ liệu cho thao tác vừa bấm. */
  async _confirmFavoriteState(source, targetId, enabled, context) {
    let contacts
    try {
      const data = await this.requestDirectory('/directories/favorites/default', {}, context)
      contacts = mapFavoriteContacts(data)
    } catch {
      // Lượt đọc thất bại không xác nhận được thay đổi. Nếu đã đổi phiên, hủy tác vụ cũ ngay.
      assertSessionContext(context)
      return false
    }
    if (!contacts) return false

    /** So theo nguồn và ID gốc vì hai nguồn có thể trả cùng ID cho hai liên hệ khác nhau. */
    function matchesTarget(contact) {
      return contact.source === source && contact.sourceEntryId === String(targetId)
    }

    if (contacts.some(matchesTarget)) return enabled
    // Chỉ xác nhận đã bỏ khi mọi mục trong danh sách đều có đủ dữ liệu để đối chiếu.
    return !enabled && contacts.every((contact) => contact.source && contact.sourceEntryId)
  }

  /** Gửi lệnh thêm/bỏ yêu thích tới Dird. Nếu gặp 409, đọc một lần để xác nhận lại trạng thái. */
  async _sendFavoriteRequest(context, host, token, source, targetId, enabled) {
    const fetch = createSessionFetch(context)
    const result = await fetch(
      host +
        '/api/dird/0.1/directories/favorites/' +
        encodeURIComponent(source) +
        '/' +
        encodeURIComponent(targetId),
      {
        method: enabled ? 'PUT' : 'DELETE',
        headers: { 'X-Auth-Token': token, Accept: 'application/json' },
        signal: AbortSignal.timeout(3500),
      },
    )
    if (result.status === 404) return false
    if (result.ok) return true
    // Cùng một mã xung đột có thể đến từ thao tác ở thiết bị khác, nên kiểm tra trạng thái thực tế.
    if (
      result.status === 409 &&
      (await this._confirmFavoriteState(source, targetId, enabled, context))
    )
      return true
    throw localizedError('logic.favorites.writeFailed', { status: result.status })
  }

  /** Ghi nhận trạng thái yêu thích mới vào contact, cache định danh và danh sách hiển thị sau ACK. */
  _commitFavoriteState(contact, enabled, source, previousId, resolvedRawId, context) {
    assertSessionContext(context)
    contact.isFavorite = enabled
    contact.source = source
    if (resolvedRawId) contact.rawId = resolvedRawId
    if (contact.uuid && this.state.identities.has(contact.uuid)) {
      const cached = this.state.identities.get(contact.uuid)
      if (cached !== contact) {
        cached.isFavorite = enabled
        cached.source = source
        if (resolvedRawId) cached.rawId = resolvedRawId
      }
    }
    this.defaultSourceName = source
    const ids = [previousId, contact.uuid, contact.id, contact.rawId, contact.number]
      .filter(Boolean)
      .map(String)
    this.favoriteIds = enabled
      ? [...new Set([...this.favoriteIds, ...ids])]
      : this.favoriteIds.filter((value) => !ids.includes(value))
    this.favoritesMutationVersion += 1
    this.pendingFavoritesRead = null
    this._syncFavoritesCacheAfterToggle(contact, enabled)
  }

  /** Tra ID liên hệ theo UUID trong đúng nguồn công bố kết quả SQL trước khi gửi lệnh ghi. */
  async _resolveVerifiedDirdFavoriteEntry(contact, sourceUuid, context) {
    if (!isWazoUserUuid(contact.uuid) || !isWazoUserUuid(sourceUuid))
      throw localizedError('logic.favorites.sourceIdInvalid')

    /** Giữ lại đúng bản ghi Dird khớp UUID và có định danh entry hợp lệ để thao tác yêu thích. */
    function isVerifiedEntry(member) {
      return member.uuid === contact.uuid && member.sourceEntryId
    }

    const page = await this.readDirectoryPage(
      { uuid: contact.uuid, limit: 2, offset: 0 },
      context,
      undefined,
      { uuid: sourceUuid, name: contact.source },
    )
    const matches = page.contacts.filter(isVerifiedEntry)
    if (matches.length !== 1 || page.filtered > page.contacts.length)
      throw localizedError('logic.favorites.contactUnverified')
    return { id: matches[0].sourceEntryId, source: matches[0].source }
  }

  /** Cập nhật Yêu thích khi thao tác ghi thành công hoặc lượt đọc xác nhận trạng thái mong muốn. */
  async setContactFavorite(contact, enabled, context = captureSessionContext()) {
    const token = this.authService.getToken()
    // Thiếu token thì dừng trước khi gọi server; không gửi request bằng credential rỗng hoặc tự
    // tạo token thay thế.
    if (!token) throw localizedError('logic.auth.sessionEnded')
    const host = this.authService.getHostUrl()
    const id = String(contact.rawId || contact.id || contact.uuid)
    const sourceUuid = contact.directorySourceUuid
    if (sourceUuid) {
      // UUID SQL là định danh người dùng, không mặc định là ID bản ghi Yêu thích của Dird.
      const entry =
        contact.dirdFavoriteEntry ||
        (await this._resolveVerifiedDirdFavoriteEntry(contact, sourceUuid, context))
      const updated = await this._sendFavoriteRequest(
        context,
        host,
        token,
        entry.source,
        entry.id,
        enabled,
      )
      assertSessionContext(context)
      const cached = this.state.identities.get(contact.uuid)
      if (contact.directorySourceUuid === sourceUuid)
        contact.dirdFavoriteEntry = updated ? entry : null
      if (cached?.directorySourceUuid === sourceUuid)
        cached.dirdFavoriteEntry = updated ? entry : null
      if (!updated) throw localizedError('logic.favorites.contactRemoved')
      this._commitFavoriteState(contact, enabled, entry.source, id, entry.id, context)
      return enabled
    }
    const sources = [
      ...new Set(
        [
          contact.source,
          this.defaultSourceName,
          'wazo_user',
          'wazo',
          this.directorySource?.uuid,
          'personal',
        ].filter(Boolean),
      ),
    ]
    for (const source of sources) {
      const updated = await this._sendFavoriteRequest(context, host, token, source, id, enabled)
      if (!updated) continue
      this._commitFavoriteState(contact, enabled, source, id, null, context)
      return enabled
    }
    throw localizedError('logic.favorites.noWritableSource')
  }

  /** Đồng bộ cache Yêu thích trong RAM ngay sau khi thêm hoặc bỏ dấu sao thành công. */
  _syncFavoritesCacheAfterToggle(contact, enabled) {
    if (!this.favoritesCache) return
    const targetIds = new Set([contact.uuid, contact.rawId, contact.id].filter(Boolean).map(String))
    const remaining = this.favoritesCache.contacts.filter(
      (item) =>
        ![item.uuid, item.rawId, item.id].some((value) => value && targetIds.has(String(value))),
    )
    if (!enabled) {
      this.favoritesCache = {
        ...this.favoritesCache,
        contacts: remaining,
      }
      return
    }
    if (contact.uuid && contact.number) {
      const remembered = reactive(this.rememberDirectoryContacts([contact])[0] || contact)
      this.favoritesCache = {
        ...this.favoritesCache,
        contacts: [remembered, ...remaining],
      }
    }
  }

  /** Đối chiếu các định danh hợp lệ của liên hệ với danh sách favorite đang giữ trong RAM. */
  isFavorite(id, uuid = null, number = null) {
    if (!id && !uuid && !number) return false
    return (
      Boolean(id && (this.favoriteIds || []).includes(String(id))) ||
      Boolean(uuid && (this.favoriteIds || []).includes(String(uuid))) ||
      Boolean(number && (this.favoriteIds || []).includes(String(number)))
    )
  }

  /**
   * Quy đổi presence và trạng thái đường dây thành trạng thái Web theo thứ tự ưu tiên bận,
   * đổ chuông và trực tuyến/vắng mặt/ngoại tuyến; bỏ qua cờ do_not_disturb của Wazo để liên hệ
   * đang rảnh và có kết nối vẫn hiển thị theo trạng thái thực tế của đường dây.
   */
  statusOf(uuid) {
    const p = uuid && this.presences[uuid]
    if (!p) return { key: 'offline', label: t('logic.presence.offline') }
    const lines = extractLinePresenceStates(p)
    if (lines.some((s) => s === 'talking' || s === 'holding'))
      return { key: 'busy', label: t('logic.presence.busy') }
    if (lines.some((s) => s === 'ringing' || s === 'progressing'))
      return { key: 'ringing', label: t('logic.presence.ringing') }
    const online = lines.length
      ? lines.some((s) => s !== 'unavailable')
      : p.connected === true ||
        p.state === 'available' ||
        p.state === 'online' ||
        p.state === 'away'
    if (!online || p.state === 'unavailable' || p.state === 'offline')
      return { key: 'offline', label: t('logic.presence.offline') }
    if (p.state === 'away') return { key: 'away', label: t('logic.presence.away') }
    return { key: 'online', label: t('logic.presence.online') }
  }

  /** Kiểm tra liên hệ theo UUID/máy lẻ/object có đang đủ điều kiện nhận cuộc gọi hay không. */
  isContactAvailableForCall(contactOrUuidOrExt) {
    if (!contactOrUuidOrExt) return false
    let contact = null
    let uuid = ''
    if (typeof contactOrUuidOrExt === 'object') {
      contact = contactOrUuidOrExt
      uuid = contact.uuid || ''
    } else {
      const str = String(contactOrUuidOrExt).trim()
      contact = this.findContactByExtension(str) || this.findContactByUuid(str)
      uuid = contact?.uuid || (this.presences?.[str] ? str : '')
    }

    // Presence cũ không được phép cấp quyền mời. Caller làm mới theo lô trước khi gửi lệnh.
    if (
      uuid &&
      this.state.presenceCheckedAt[uuid] !== undefined &&
      this.directoryContactStatus(uuid).status === 'unknown'
    )
      return false
    const p = uuid && this.presences?.[uuid]
    if (!p) {
      if (contact) {
        return contact.status === 'online'
      }
      return false
    }

    // Đánh giá khả năng nhận cuộc gọi theo trạng thái kết nối và đường dây SIP thực tế.
    // 1. Chặn nếu trạng thái state là offline hoặc unavailable
    if (p.state === 'unavailable' || p.state === 'offline') return false

    // 2. Đối chiếu mảng lines từ Wazo Chatd (chuẩn WazoPresencesResponse.java)
    const lines = extractLinePresenceStates(p)
    if (lines.length > 0) {
      // Chặn nếu có bất kỳ line nào đang bận hoặc đổ chuông
      const isBusy = lines.some((s) => ['talking', 'holding', 'ringing', 'progressing'].includes(s))
      if (isBusy) return false
      // Phải có ít nhất 1 line available
      return lines.some((s) => s === 'available')
    }

    return p.line_state === 'available' || p.state === 'available' || p.connected === true
  }

  /** Đọc một lô Presence qua cùng API Chatd, giữ nguyên payload và giới hạn thời gian chờ. */
  async _readPresenceBatch(uuids, fetch, token, signal) {
    const host = this.authService.host.startsWith('http')
      ? this.authService.host
      : `https://${this.authService.host}`
    const timeout = AbortSignal.timeout(3000)
    const response = await fetch(
      `${host}/api/chatd/1.0/users/presences?user_uuid=${uuids.map(encodeURIComponent).join(',')}`,
      {
        headers: { 'X-Auth-Token': token, Accept: 'application/json' },
        cache: 'no-store',
        signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
      },
    )
    if (!response.ok || signal?.aborted) return null
    const { items } = await response.json()
    if (signal?.aborted) return null
    const records = Array.isArray(items)
      ? items
      : items && typeof items === 'object'
        ? Object.entries(items).map(([uuid, presence]) => ({ uuid, ...presence }))
        : []
    return new Map(records.map((record) => [record?.uuid || record?.user_uuid, record]))
  }

  /** Đọc trực tiếp Presence của một người để khôi phục lời mời, không ghi đè cache WebSocket. */
  async readContactPresence(uuid, signal) {
    const token = this.authService.getToken()
    // Bỏ tác vụ nếu chưa xác định được người gọi hoặc lượt đọc đã bị hủy.
    if (!uuid || !token || signal?.aborted) return null
    const records = await this._readPresenceBatch([uuid], createSessionFetch(), token, signal)
    return records?.get(uuid) ?? null
  }

  /** Tải trạng thái cho các UUID trong danh bạ theo lô và cập nhật nhãn trạng thái từng liên hệ. */
  async loadPresencesForContacts(
    contacts,
    invalidateOnFailure = false,
    { supersede = false, signal } = {},
  ) {
    const sessionContext = captureSessionContext()
    const fetch = createSessionFetch(sessionContext)
    if (!Array.isArray(contacts) || contacts.length === 0) return contacts
    const token = this.authService.getToken()
    // Thiếu token thì dừng trước khi gọi server; không gửi request bằng credential rỗng hoặc tự
    // tạo token thay thế.
    if (!token) return contacts

    const uuids = [...new Set(contacts.map((contact) => contact.uuid).filter(Boolean))]
    // Lượt kiểm tra trước khi gọi phải thay thế cả request nền đã bắt đầu trước đó.
    if (supersede) for (const uuid of uuids) this.presenceRevisions.set(uuid, Symbol())
    const pendingRevisions = new Map(uuids.map((uuid) => [uuid, this.presenceRevisions.get(uuid)]))
    const service = this

    /** Khi snapshot không xác nhận được người nhận, bỏ giá trị cũ nếu chưa có event mới. */
    function markUnknown(uuid) {
      if (pendingRevisions.get(uuid) !== service.presenceRevisions.get(uuid)) return
      delete service.presences[uuid]
      service.state.presenceCheckedAt[uuid] = -Infinity
      service.presenceRevisions.set(uuid, Symbol())
      const contact = service.state.identities.get(uuid)
      if (contact) service.applyDirectoryPresence(contact)
    }

    if (uuids.length === 0) return contacts

    try {
      for (let offset = 0; offset < uuids.length; offset += DIRECTORY_PAGE_SIZE) {
        if (signal?.aborted) return contacts
        const batch = uuids.slice(offset, offset + DIRECTORY_PAGE_SIZE)
        const byUuid = await this._readPresenceBatch(batch, fetch, token, signal)
        if (signal?.aborted) return contacts
        if (!byUuid) {
          if (invalidateOnFailure) for (const uuid of batch) markUnknown(uuid)
          continue
        }
        for (const uuid of batch) {
          // Một event hoặc request mới hơn đã cập nhật thì response này không được ghi đè.
          if (pendingRevisions.get(uuid) !== this.presenceRevisions.get(uuid)) continue
          if (hasPresenceState(byUuid.get(uuid)))
            this.storeDirectoryPresence(uuid, byUuid.get(uuid))
          else markUnknown(uuid)
        }
      }
    } catch (e) {
      if (signal?.aborted) return contacts
      if (invalidateOnFailure && isSessionContextCurrent(sessionContext))
        for (const uuid of uuids) markUnknown(uuid)
      logger.warn('API', 'Không thể nạp trạng thái presence từ chatd:', e.message)
    }
    if (isSessionContextCurrent(sessionContext)) {
      for (const contact of contacts) this.applyDirectoryPresence(contact)
    }
    return contacts
  }

  /** Gắn nhãn và cờ thiết bị theo snapshot của UUID vào bản ghi liên hệ. */
  applyDirectoryPresence(contact) {
    const uuid = contact.uuid
    const status = this.directoryContactStatus(uuid)
    const presence = this.presences[uuid]
    const label = String(presence?.status || '').toLowerCase()
    Object.assign(contact, status, {
      isMobileApp: Boolean(
        presence &&
        status.status !== 'offline' &&
        status.status !== 'unknown' &&
        (presence.mobile ||
          label.includes('android') ||
          (Array.isArray(presence.lines) && presence.lines.some((line) => line?.mobile))),
      ),
    })
  }

  /** Trả Presence khi chính nội dung status còn mới, tránh dùng lời mời cũ vừa có event đường dây. */
  getRecentContactPresence(uuid, maxAge) {
    const presence = this.presences[uuid]
    const statusTime = presence && this.presenceStatusTimes.get(presence)
    return Number.isFinite(statusTime) && Date.now() - statusTime <= maxAge ? presence : null
  }

  /** Ghi snapshot và theo dõi riêng thời điểm nhận status và thời điểm xác nhận kết nối. */
  storeDirectoryPresence(uuid, record, confirmsState = true, hasNewStatus = true) {
    const previous = this.presences[uuid]
    const statusTime = hasNewStatus ? Date.now() : this.presenceStatusTimes.get(previous)
    // Event chỉ mang nội dung status có thể cập nhật nhãn, nhưng không chứng minh kết nối mới.
    if (confirmsState) {
      this.presenceRevisions.set(uuid, Symbol())
      this.state.presenceCheckedAt[uuid] = Date.now()
    }
    this.presences[uuid] = record
    if (typeof record.status === 'string' && Number.isFinite(statusTime))
      this.presenceStatusTimes.set(this.presences[uuid], statusTime)
    const contact = this.state.identities.get(uuid)
    if (contact) this.applyDirectoryPresence(contact)
  }

  /** Đánh dấu snapshot cần làm mới khi socket rớt và bỏ các REST response bắt đầu trước đó. */
  invalidateDirectoryPresence() {
    const uuids = new Set([
      ...Object.keys(this.state.presenceCheckedAt),
      ...this.pendingPresence.keys(),
    ])
    this.pendingPresence.clear()
    this.presenceStatusTimes = new WeakMap()
    for (const uuid of uuids) {
      this.presenceRevisions.set(uuid, Symbol())
      this.state.presenceCheckedAt[uuid] = -Infinity
      const contact = this.state.identities.get(uuid)
      if (contact) this.applyDirectoryPresence(contact)
    }
  }

  /**
   * Áp dụng một event presence vào bản đồ UUID và liên hệ tương ứng, không đoán người dùng bằng
   * tên.
   */
  updateSinglePresence(presenceRecord) {
    const uuid = presenceRecord?.uuid || presenceRecord?.user_uuid
    if (!uuid) return
    if (this.state.identities.has(uuid) || this.state.presenceCheckedAt[uuid] !== undefined) {
      const updatedPresence = { ...this.presences[uuid], ...presenceRecord }
      // Nếu event chỉ gửi trạng thái tổng hợp mới, bỏ snapshot từng line cũ để nó không che event.
      if (
        !Array.isArray(presenceRecord.lines) &&
        LINE_PRESENCE_STATES.has(presenceRecord.line_state)
      ) {
        delete updatedPresence.lines
      }
      this.storeDirectoryPresence(
        uuid,
        updatedPresence,
        hasPresenceState(presenceRecord),
        typeof presenceRecord.status === 'string',
      )
    }
  }

  /** Xóa danh bạ/presence/favorite/request tạm để không lẫn dữ liệu giữa các tài khoản. */
  reset() {
    this.pendingFavorites.clear()
    this.pendingLookups.clear()
    this.pendingPresence.clear()
    this.pendingUuidBatches.clear()
    this.hydratedMemberUuids.clear()
    this.extensionChecks.clear()
    this.presenceRevisions.clear()
    this.presenceStatusTimes = new WeakMap()
    this.pendingSource = null
    this.pendingFavoritesRead?.controller?.abort()
    this.pendingFavoritesRead = null
    this.directorySource = null
    this.favoritesCache = null
    this.favoritesMutationVersion += 1
    this.state.identities.clear()
    this.state.presenceCheckedAt = {}
    this.defaultSourceName = 'wazo_user'
    this.presences = {}
    this.favoriteIds = []
    logger.info('API', 'Đã dọn dẹp sạch toàn bộ cache danh bạ và hiện diện.')
  }

  /** Tìm liên hệ trong cache hiện tại bằng máy lẻ đã chuẩn hóa, không tự gọi HTTP. */
  findContactByExtension(ext) {
    if (!ext) return null
    const cleanTarget = String(ext).split('@')[0].trim()
    const verified = this.extensionChecks.get(cleanTarget)
    // Kết quả tra chính xác mới hơn cache giao diện có thể biết số vừa đổi người sử dụng.
    if (verified && Date.now() - verified.time < 15000) return verified.contact
    const matches = new Map()
    for (const contact of this.state.identities.values()) {
      if (normalizeExtension(contact.number) === cleanTarget || contact.uuid === cleanTarget)
        matches.set(contact.uuid || contact.rawId || contact.id, contact)
    }
    return matches.size === 1 ? matches.values().next().value : null
  }

  /** Preview ưu tiên cache. Lượt quay số đọc Dird mới và thay quyền ghi của request preview cũ. */
  async getOrLookupContact(ext, { fresh = false, expectedUuid } = {}) {
    const extension = normalizeExtension(ext)
    if (!extension) return null
    const checked = this.extensionChecks.get(extension)
    if (!fresh && checked && Date.now() - checked.time < 15000) return checked.contact
    if (!fresh && this.pendingLookups.has(extension)) return this.pendingLookups.get(extension)
    const context = captureSessionContext()
    const service = this

    /** Chỉ lượt tra mới nhất còn quyền cập nhật định danh và cache máy lẻ. */
    async function resolveContact() {
      const result = await service.verifyDirectoryExtension(extension, context, expectedUuid)
      assertSessionContext(context)
      if (service.pendingLookups.get(extension) !== pending) {
        const latest = service.pendingLookups.get(extension)
        return latest ? await latest : (service.extensionChecks.get(extension)?.contact ?? null)
      }
      if (!result) {
        service.extensionChecks.delete(extension)
        return null
      }
      const contact = service.rememberDirectoryContacts([result])[0]
      if (service.extensionChecks.size >= IDENTITY_CACHE_LIMIT)
        service.extensionChecks.delete(service.extensionChecks.keys().next().value)
      service.extensionChecks.set(extension, { contact, time: Date.now() })
      return contact
    }

    if (fresh) this.extensionChecks.delete(extension)
    const pending = resolveContact()
    this.pendingLookups.set(extension, pending)
    try {
      return await pending
    } finally {
      if (this.pendingLookups.get(extension) === pending) this.pendingLookups.delete(extension)
    }
  }

  /** Người chọn từ trang phân trang cần kiểm tra máy lẻ hiện còn thuộc đúng UUID trước khi gọi. */
  isPagedIdentity(contact) {
    return Boolean(contact?.uuid && this.state.identities.has(contact.uuid))
  }

  /** Chỉ dùng cache cho quyền gọi nhóm nếu đã đối chiếu máy lẻ và UUID với Wazo trong lượt gần đây. */
  isVerifiedExtensionOwner(contact) {
    const checked = this.extensionChecks.get(normalizeExtension(contact?.number))
    return Boolean(
      contact?.uuid && checked?.contact?.uuid === contact.uuid && Date.now() - checked.time < 15000,
    )
  }

  /** Nạp lại trạng thái còn thiếu/quá hạn, giữ tối đa một lô nhỏ cho mỗi request. */
  async refreshDirectoryPresence(contacts, force = false, signal) {
    const service = this

    /** Chọn các liên hệ có UUID đang thiếu hoặc đã hết hạn snapshot presence. */
    function needsPresenceRefresh(contact) {
      return Boolean(
        contact?.uuid &&
        (force || service.directoryContactStatus(contact.uuid).status === 'unknown'),
      )
    }

    const needsPresence = contacts.filter(needsPresenceRefresh)
    if (signal) return this.loadPresencesForContacts(needsPresence, force, { signal })
    const pending = new Set()
    const fresh = []
    for (const contact of needsPresence) {
      const inFlight = this.pendingPresence.get(contact.uuid)
      if (inFlight) pending.add(inFlight)
      else fresh.push(contact)
    }
    if (fresh.length) {
      const request = this.loadPresencesForContacts(fresh, force)
      for (const contact of fresh) this.pendingPresence.set(contact.uuid, request)
      try {
        await request
      } finally {
        for (const contact of fresh) {
          if (this.pendingPresence.get(contact.uuid) === request)
            this.pendingPresence.delete(contact.uuid)
        }
      }
    }
    await Promise.all(pending)
    return contacts
  }

  /** Đọc trạng thái mới của riêng người sắp gọi và trả nhãn để CallService quyết định. */
  async confirmCallTargetPresence(contact) {
    const context = captureSessionContext()
    // Thiếu UUID hoặc token thì không thể đối chiếu trạng thái thật với máy lẻ.
    if (!contact.uuid || !this.authService.getToken()) return 'unknown'
    await this.loadPresencesForContacts([contact], true, { supersede: true })
    assertSessionContext(context)
    return this.directoryContactStatus(contact.uuid).status
  }

  /** Đọc cache tên cho cuộc gọi đang hiện và giữ độc lập với trang danh bạ đã chọn. */
  getKnownContacts() {
    return [...this.state.identities.values()]
  }

  /** Tra và xác nhận từng người mời trước khi gửi lệnh, kể cả khi người đó ở trang khác. */
  async prepareGroupTargets(targets) {
    const context = captureSessionContext()
    const candidates = new Map()
    const rejections = []
    for (const target of targets) {
      const extension = normalizeExtension(typeof target === 'object' ? target?.number : target)
      if (!extension || extension === this.authService.getCurrentExtension()) continue
      candidates.set(extension, typeof target === 'object' ? target.uuid : null)
    }
    const resolved = []
    for (const [extension, expectedUuid] of candidates) {
      assertSessionContext(context)
      try {
        const cached = this.findContactByExtension(extension)
        const contact =
          !cached || expectedUuid || this.isPagedIdentity(cached)
            ? await this.getOrLookupContact(extension, { fresh: true, expectedUuid })
            : cached
        if (!contact || (expectedUuid && contact.uuid !== expectedUuid)) {
          rejections.push({
            key:
              expectedUuid && contact
                ? 'logic.directory.extensionChanged'
                : 'logic.directory.extensionMissing',
            params: { extension },
          })
          continue
        }
        resolved.push(contact)
      } catch {
        rejections.push({ key: 'logic.directory.extensionUnconfirmed', params: { extension } })
      }
    }
    assertSessionContext(context)

    const service = this
    /** Chọn các định danh trong cache phân trang cần làm mới snapshot trước khi mời. */
    function isPagedTarget(contact) {
      return service.isPagedIdentity(contact)
    }

    await this.loadPresencesForContacts(resolved.filter(isPagedTarget), true, { supersede: true })
    assertSessionContext(context)
    const extensions = []
    for (const contact of resolved) {
      if (this.isContactAvailableForCall(contact))
        extensions.push(normalizeExtension(contact.number))
      else {
        rejections.push({
          key: 'logic.directory.contactRejected',
          params: { name: contact.name },
          reasonKey:
            contact.status && contact.status !== 'unknown' && contact.statusLabel
              ? 'logic.presence.' + contact.status
              : 'logic.directory.contactUnavailable',
        })
      }
    }

    /** Dịch lý do từ kết quả kiểm tra ban đầu mỗi lần giao diện đọc danh sách bị từ chối. */
    function translateRejection({ key, params, reasonKey }) {
      return t(key, reasonKey ? { ...params, reason: t(reasonKey) } : params)
    }

    return {
      extensions,
      /** Trả danh sách lý do bằng ngôn ngữ hiện tại mà không xác minh lại các máy lẻ. */
      get rejected() {
        return rejections.map(translateRejection)
      },
    }
  }

  /**
   * Tìm liên hệ theo UUID/định danh có trong cache hiện tại; không suy danh tính từ tên hiển
   * thị.
   */
  findContactByUuid(uuid) {
    if (!uuid) return null
    const cleanUuid = String(uuid).trim()
    return this.state.identities.get(cleanUuid) || null
  }
}
