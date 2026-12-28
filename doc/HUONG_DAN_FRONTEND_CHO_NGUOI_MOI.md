# Hướng dẫn frontend từ đầu đến cuối cho người mới

Cập nhật 07/12/2026. Bản Web hiện hành chạy luồng **Chọn khu vực (V1 / V3) → Kiểm tra TLS → Single ID SSO** (chi tiết cấu hình và API đa site xem [Hướng dẫn đa site V1 / V3](HUONG_DAN_DA_SITE_V1_V3.md)); `frontend/src/` gồm **60 module Web** (`.js`/`.vue`, cộng 3 file từ điển `locales/*.json`) và bộ kiểm thử frontend đạt **264 test** trên **30 file** Vitest. Trạng thái Không làm phiền (`dnd`) và icon `'status-busy'` đã được gỡ bỏ hoàn toàn khỏi thanh trạng thái và danh bạ; bổ sung trang công khai `/download` (`DownloadView.vue`) cùng tab quản lý phát hành APK (`AdminReleasesPanel.vue`) trong `/admin`. Lịch sử cuộc gọi giới hạn phạm vi 7 ngày gần nhất và độ dài máy lẻ tìm kiếm (4/5 số) đọc động theo site đang đăng nhập. [Luồng danh bạ và nhóm gọi](refactor/KE_HOACH_DANH_BA_VA_NHOM_GOI.md).

Danh bạ và bộ chọn thành viên gửi điều kiện tìm kiếm đến FastAPI. Backend xác minh quyền nguồn và chọn Dird hoặc PostgreSQL Wazo theo cấu hình. Yêu thích đọc từ Dird và bổ sung số thiếu qua API thành viên trong chính nguồn đã xác định. [Các API và cách đối chiếu trong Postman](SMARTCALL_API_POSTMAN.md).

Trong `/admin`, `AdminView.vue` đọc Phê duyệt và Chuyển site qua `adminApi.js`. Khi bấm vào một trong hai tab hoặc bấm **Làm mới**, Web đọc lại danh sách tương ứng. Android đăng nhập thành công sẽ đưa hồ sơ Web đang chờ của cùng email và site sang **Đã phê duyệt**, với người duyệt `smartcall-android`. Sau khi Android hoàn tất chuyển site, lần đọc tiếp theo hiển thị yêu cầu chuyển ở **Đã xử lý** và gỡ hồ sơ phê duyệt site cũ khỏi hàng chờ. Cả hai danh sách có tab **Đã từ chối** với tìm kiếm và phân trang. Lịch sử Phê duyệt vẫn dùng bộ lọc site đang chọn.

Tab **Thống kê** ở `/admin` dùng `AdminStatisticsPanel.vue` để hiển thị số liệu theo ngày và tổng online/offline của site. `useAdminStatistics.js` gọi `GET /api/admin/statistics` với `from`, `to` và `site`. Thẻ Tổng tài khoản lấy số của ngày cuối khoảng. Nút **Sao chép bảng** dùng kết quả của site và khoảng ngày đã áp dụng để dán vào Excel. Nút **Làm mới trạng thái hiện tại** gọi `GET /api/admin/statistics/presence` để đọc số online/offline mới từ Chatd. Khi đổi site, phần trạng thái chờ lần bấm tiếp theo. `useWebUsage.js` ghi lượt mở sau đăng nhập và ghi online khi SIP đăng ký qua `POST /api/auth/web-usage`. Ngày của báo cáo theo giờ Việt Nam. Backend ghi lượt đăng nhập Android khi `/api/v1/auth` cấp phiên thành công. `usage_listener.py` nghe trạng thái SIP, tính người đã online qua Web và Android kể cả khi Admin đóng. Tài khoản đã tính được bỏ qua đến 00:00 giờ Việt Nam, lúc đó backend đọc lại những đường SIP còn kết nối.

Backend tính **Tổng cuộc gọi** theo mã hội thoại trong từng tenant từ các CDR không bị chặn, dùng ID CDR nếu thiếu mã hội thoại. **Cuộc gọi đi** chỉ tính các cuộc nội bộ có máy lẻ nguồn. Hai cột **Lượt gọi đến đã nghe** và **Lượt gọi nhỡ** tính theo người nhận có kết quả trong CDR. Ví dụ một cuộc gọi nhóm có 5 người bắt máy và 5 người nhỡ sẽ ghi 1 cuộc, 1 cuộc gọi đi, 5 lượt đã nghe và 5 lượt nhỡ.

**Số người sử dụng** (thẻ thứ tư trên lưới 3×3) cũng đọc từ CDR của tổng đài trong cùng khoảng ngày Việt Nam: đếm duy nhất `(tenant_uuid, user_uuid)` cho người gọi đi (`role = 'source'`, dù đầu kia nghe, từ chối, quá 30 giây hay người gọi tự hủy) và người nhận đã nhấc máy (`role = 'destination'`, `answered IS TRUE`). Người chỉ bị gọi nhỡ hoặc từ chối cả ngày mà không gọi lại không bị tính. Tổng kỳ nhiều ngày dùng `GROUPING SETS` để đếm duy nhất trên toàn khoảng, không cộng dồn từng ngày. Thẻ **Lượt gọi nhỡ** vẫn giữ nguyên.

**Tổng thời gian đàm thoại** lấy giây kết nối từ lúc bắt máy đến lúc kết thúc trong CDR. Backend chỉ tính một lần phần thời gian các nhánh cùng hội thoại và tenant chồng lên nhau. Cuộc qua 00:00 được chia thời lượng vào từng ngày giờ Việt Nam. CDR đã kết nối nhưng thiếu mã hội thoại hoặc mốc kết thúc hợp lệ làm trống thời lượng ngày liên quan và tổng của kỳ chứa ngày đó. Thẻ và bảng ngày hiển thị dạng giờ:phút:giây, còn bảng sao chép giữ số giây để tính tiếp trong Excel. Chín thẻ xếp 3×3 trên màn hình rộng và hai cột trên điện thoại.

## Cách đọc tài liệu

Đọc các chương đầu theo thứ tự nếu bạn mới tham gia. Khi sửa một chức năng, mở chương luồng tương ứng và danh mục file ở cuối. Có thể dùng mục lục bên dưới hoặc Outline của editor để chuyển giữa các chương.

1. Bắt đầu từ khái niệm và cách chạy.
2. Hiểu cấu trúc và cách Web khởi động.
3. Theo luồng đăng nhập Single ID, danh bạ và gọi một người.
4. Đọc gọi nhóm, lịch sử, cài đặt thiết bị và quản trị.
5. Hiểu request, response, state và sự kiện.
6. Đọc phân tích lớp API so với Android.
7. Dùng danh mục file, API và bài thực hành để tự lần code.

Không cần thuộc cả 60 module source. Lần đầu chỉ cần nắm `index.html`, `main.js`, `App.vue`, `router/index.js`, `createServices.js` và một chức năng đang làm.

## Mục lục tra cứu

- [1 Những khái niệm cần biết trước khi mở code](#1-những-khái-niệm-cần-biết-trước-khi-mở-code)
- [2 Chạy dự án và biết file nào cần nhìn](#2-chạy-dự-án-và-biết-file-nào-cần-nhìn)
- [3 Vì sao thư mục được chia như hiện tại](#3-vì-sao-thư-mục-được-chia-như-hiện-tại)
- [4 Từ khi mở URL đến khi thấy trang](#4-từ-khi-mở-url-đến-khi-thấy-trang)
- [5 Đăng nhập khôi phục phiên và đăng xuất](#5-đăng-nhập-khôi-phục-phiên-và-đăng-xuất)
- [6 Danh bạ presence tìm kiếm và yêu thích](#6-danh-bạ-presence-tìm-kiếm-và-yêu-thích)
- [7 Gọi một người từ lúc bấm nút đến khi nghe âm thanh](#7-gọi-một-người-từ-lúc-bấm-nút-đến-khi-nghe-âm-thanh)
- [8 Gọi nhóm và vì sao có service riêng](#8-gọi-nhóm-và-vì-sao-có-service-riêng)
- [9 Tin nhắn phòng trực tiếp và phòng nhóm](#9-tin-nhắn-phòng-trực-tiếp-và-phòng-nhóm)
- [10 Lịch sử cuộc gọi và bản ghi âm](#10-lịch-sử-cuộc-gọi-và-bản-ghi-âm)
- [11 Cài đặt hệ thống](#11-cài-đặt-hệ-thống)
- [12 Theo một request HTTP từ đầu đến cuối](#12-theo-một-request-http-từ-đầu-đến-cuối)
- [13 WebSocket sự kiện và cập nhật giao diện](#13-websocket-sự-kiện-và-cập-nhật-giao-diện)
- [14 Phía Android có file API còn Web thì sao](#14-phía-android-có-file-api-còn-web-thì-sao)
- [15 Đọc và sửa dự án như người mới](#15-đọc-và-sửa-dự-án-như-người-mới)
- [16 Những giới hạn người mới cần biết](#16-những-giới-hạn-người-mới-cần-biết)
- [17 Danh mục từng file source và lý do đặt tại đó](#17-danh-mục-từng-file-source-và-lý-do-đặt-tại-đó)
- [18 Các file cấu hình tài nguyên và kiểm thử](#18-các-file-cấu-hình-tài-nguyên-và-kiểm-thử)
- [19 Sổ tra các API mà source Web đang gọi](#19-sổ-tra-các-api-mà-source-web-đang-gọi)
- [20 Lộ trình đọc trong những ngày đầu](#20-lộ-trình-đọc-trong-những-ngày-đầu)
- [21 Cách đọc comment trong code](#21-cách-đọc-comment-trong-code)

## 1 Những khái niệm cần biết trước khi mở code

Bạn không cần học một mô hình kiến trúc lớn trước khi sửa dự án. Chỉ cần phân biệt bốn việc: trang nào hiển thị, khối giao diện nào được bấm, service nào xử lý và state nào được đổi.

| Khái niệm | Hiểu đơn giản | Ví dụ trong code hiện tại |
| --- | --- | --- |
| View | Một trang do router chọn theo URL | views/CallsView.vue tại /calls |
| Component | Một khối giao diện trong trang | DialerPanel, ActiveCallPanel, DirectoryPanel, ContactCard |
| Service | Thực hiện nghiệp vụ hoặc nói chuyện với Wazo/backend | CallService trong services/calls/callService.js |
| State | Dữ liệu Vue theo dõi để vẽ lại UI | callState.activeCall, userSessionState |
| Composable | Hàm use... quản lý tương tác hoặc tài nguyên của Vue | useDirectoryResults, useMicrophoneMeter |
| Helper/mapper | Hàm đổi hoặc định dạng dữ liệu, không tự gọi API | mapDirectoryContacts, getAvatarInitials |

Một file .vue có template (HTML và sự kiện), script setup (dữ liệu/hàm) và style (CSS). ref thường giữ một giá trị; reactive giữ object có thể được Vue theo dõi; computed tính dữ liệu hiển thị từ state khác. Nếu service thay đổi state danh bạ hoặc cuộc gọi qua proxy Vue, DirectoryPanel hoặc ActiveCallPanel tự vẽ lại. Vì vậy sửa dữ liệu cần đi qua state/proxy đang được theo dõi, không chỉ sửa một object thô đứng ngoài nó.

Frontend chạy trong trình duyệt. Backend FastAPI trong thư mục `backend/` phục vụ Single ID (`/api/auth/*`), danh bạ (`/api/directory/*`), nhóm gọi (`/api/call-groups*`) và quản trị (`/api/admin/*`), còn thoại/WebSocket và CDR gọi trực tiếp Wazo qua SDK và HTTP. Mã Android trong FileQuest dùng để tham khảo, không tham gia build.

SDK là thư viện @wazo/sdk. HTTP là request/response như lấy danh bạ; WebSocket mang sự kiện như có tin nhắn mới; WebRTC/SIP thiết lập thoại và media. Có token đăng nhập không đồng nghĩa thoại đã đăng ký SIP thành công.

Các lớp như PhoneAdapter hoặc CallControlApi vẫn là JavaScript bình thường: một lớp giữ cách dùng thiết bị/SDK, lớp kia chứa API điều khiển cuộc gọi trên server. Tên lớp không tạo thêm một framework.

## 2 Chạy dự án và biết file nào cần nhìn

### Chạy từ gốc clone

Cần Node đáp ứng engines trong frontend/package.json; bản đã kiểm tra dùng Node 22.19.0.

```powershell
npm --prefix frontend ci
# Chỉ tạo .env nếu chưa có
if (!(Test-Path frontend/.env)) {
  Copy-Item frontend/.env.example frontend/.env
}
npm run dev
```

Điền VITE_WAZO_HOST trong frontend/.env bằng host tổng đài phù hợp môi trường. Không đưa secret IdP vào biến VITE_ vì Vite có thể đưa giá trị vào bundle của trình duyệt. Không ghi đè .env đang dùng của người khác.

package.json ở gốc chỉ chuyển lệnh vào frontend. Ví dụ npm run build ở gốc chạy npm --prefix frontend run build. Dependency của Web và lockfile nằm trong frontend. Không cần cài lại dependency riêng ở gốc chỉ vì thấy package.json ở đó.

| Lệnh tại gốc | Mục đích | Đầu ra |
| --- | --- | --- |
| npm run dev | Chạy Vite để phát triển | URL local do terminal thông báo |
| npm run build | Build Web production | frontend/dist |
| npm test | Chạy Vitest một lượt | Kết quả các ca test |
| npm run lint | Kiểm tra một số lỗi mã/template | Danh sách lỗi ESLint |
| npm run check | Lint, ranh giới kiến trúc, test, build | Kết quả kiểm tra tổng hợp |

Format được kiểm tra riêng bằng npm --prefix frontend run format:check. Dev server phục vụ phát triển không phải backend nghiệp vụ của SmartCall. npm run build cũng không tự triển khai website lên server.

### Thư mục sinh tự động

node_modules chứa dependency và cache; dist chứa kết quả build. Không sửa chúng để sửa tính năng vì lần cài/build sau có thể ghi đè. .gitignore ngăn đưa các phần này lên Git, không làm chúng biến mất trên máy.

scripts, tests, eslint.config.js và vitest.config.js là mã/cấu hình kiểm tra cần giữ trong repository. Trong clone chúng nằm dưới frontend. Nếu test báo sai thì kiểm tra source và hợp đồng trước, không xóa test chỉ để kết quả xanh.

## 3 Vì sao thư mục được chia như hiện tại

Cập nhật ngày 07/12/2026: giữ cấu trúc phẳng bỏ `app/core/features/shared`, giữ 2 module đa site (`components/common/SiteSelectorShell.vue`, `composables/useCertificateTrust.js`), bổ sung 3 module quản lý phát hành và tải APK (`components/common/AdminReleasesPanel.vue`, `services/data/releaseService.js`, `views/DownloadView.vue`). Services được gom một cấp theo nhóm chức năng.

Cây source hiện tại có **60 module Web** (`.js`/`.vue`, kiểm chứng bởi `check-architecture.mjs`, chưa tính 3 file JSON trong `locales/`). `CallsView.vue` giữ khoảng 800 dòng (đã gồm comment giải thích); phần UI được chia sang các component có tên cụ thể. Độ sâu lớn nhất dưới `src` là hai tầng thư mục: ví dụ `components/call`.

```text
frontend/src/
├── components/
│   ├── call/
│   │   ├── ActiveCallPanel.vue
│   │   ├── CallHistoryPanel.vue
│   │   ├── AddParticipantModal.vue
│   │   ├── DialerPanel.vue
│   │   └── IncomingCallModal.vue
│   ├── common/
│   │   ├── AdminAccountsPanel.vue
│   │   ├── AdminReleasesPanel.vue
│   │   ├── AppToast.vue
│   │   ├── LanguageSelector.vue
│   │   ├── SettingsModal.vue
│   │   ├── SiteSelectorShell.vue
│   │   ├── UiIcon.vue
│   │   └── UserAvatar.vue
│   ├── contacts/
│   │   ├── ContactCard.vue
│   │   ├── ContactPresenceDot.vue
│   │   └── DirectoryPanel.vue
│   └── layout/
│       ├── AppHeader.vue
│       └── AppSidebar.vue
├── composables/
│   ├── useCertificateTrust.js
│   ├── useDirectoryResults.js
│   └── useMicrophoneMeter.js
├── i18n/
│   ├── brand.js
│   └── index.js
├── locales/
│   ├── en.json
│   ├── ko.json
│   └── vi.json
├── router/
│   └── index.js
├── services/
│   ├── audio/
│   │   ├── audioService.js
│   │   └── wazoPhone.js
│   ├── auth/
│   │   ├── adminApi.js
│   │   ├── authService.js
│   │   ├── sdkAuthenticationGate.js
│   │   ├── sessionScope.js
│   │   └── singleIdApi.js
│   ├── calls/
│   │   ├── callApi.js
│   │   ├── callService.js
│   │   ├── groupCallService.js
│   │   └── phoneEvents.js
│   ├── common/
│   │   ├── loggerService.js
│   │   └── smartCallApi.js
│   ├── data/
│   │   ├── callGroupsService.js
│   │   ├── contactService.js
│   │   ├── historyService.js
│   │   └── releaseService.js
│   ├── realtime/
│   │   ├── wazoEventHandler.js
│   │   └── wazoEvents.js
│   ├── createServices.js
│   └── index.js
├── state/
│   ├── avatarState.js
│   ├── callState.js
│   └── sessionState.js
├── utils/
│   ├── avatar.js
│   ├── callHistoryMapper.js
│   ├── callPolicy.js
│   ├── contactMapper.js
│   ├── directorySearch.js
│   └── userProfile.js
├── views/
│   ├── AdminView.vue
│   ├── CallbackView.vue
│   ├── CallGroupsView.vue
│   ├── CallsView.vue
│   └── DownloadView.vue
├── App.vue
└── main.js
```

| Thư mục | Đặt gì ở đây | Vì sao |
| --- | --- | --- |
| views | Sáu trang chính (Calls, CallGroups, History, Callback, Admin, Download) | Mở URL nào thì tìm View tương ứng |
| components/call | Bàn phím, khung đàm thoại, modal nhận/mời cuộc gọi | Những cụm người dùng nhìn thấy trên màn hình gọi |
| components/contacts | Panel tra cứu danh bạ, thẻ liên hệ và chấm presence | DirectoryPanel giữ tab/phân trang; ContactCard hiển thị và phát sự kiện |
| components/common, layout | Modal dùng chung, Settings, bảng Admin và khung ứng dụng | Không lẫn với nghiệp vụ API |
| [UiIcon.vue](../frontend/src/components/common/UiIcon.vue) | Định nghĩa biểu tượng dùng chung | Import và gọi `<UiIcon name="phone" />`. Nếu cần chỉnh kích thước hoặc màu theo màn, truyền class hoặc thuộc tính SVG. |
| services | Nghiệp vụ, SDK, HTTP, socket, session | Đường gọi phía Web dễ lần theo; không chia thêm folder cho từng file |
| state | Trạng thái cuộc gọi, avatar và hồ sơ | Chia theo chủ sở hữu dữ liệu, không nhân bản state tại mỗi component |
| composables | Vòng đời/tương tác Vue | Tách kết quả danh bạ (`useDirectoryResults`), chứng chỉ TLS (`useCertificateTrust`) và mic meter (`useMicrophoneMeter`) khỏi trang |
| utils | Mapper và hàm thuần | Kiểm thử dữ liệu riêng mà không cần mở giao diện |
| router | Điều hướng | Ánh xạ 6 view và các đường chuyển hướng cũ về `/calls` (`assets/main.css` và `config/features.js` đã gỡ) |

Không phải mở toàn bộ cây để sửa một việc. Nếu sửa màu/nút của một liên hệ, mở `ContactCard`. Nếu sửa tạo/gọi nhóm đã lưu, mở `CallGroupsView` rồi `callGroupsService`. Nếu sửa quyền `ADD_REQ`, mở `wazoEventHandler`. Nếu sửa API hội nghị, mở `callApi`.

CallService và GroupCallService vẫn tách nhau vì thoại một nhánh và hội nghị nhiều nhánh có timer/cleanup khác nhau. Tuy nhiên cả hai đều nằm trong `services/calls`; không phải đi qua domain/adapters/state của từng feature.

`services/createServices.js` nối các dependency tại một nơi. `services/index.js` tạo bộ instance dùng cho ứng dụng thật. Việc giữ hai file giúp test tạo service với SDK được kiểm soát mà không khởi động SDK thật. Các service nghiệp vụ không import ngược `index.js`, View hoặc component.


### Các nhóm trong services

| Nhóm | Chứa gì | Khi nào tìm ở đây |
| --- | --- | --- |
| auth | `authService`, `sdkAuthenticationGate`, `sessionScope`, `singleIdApi`, `adminApi` | Đăng nhập/khôi phục/thu hồi phiên, Single ID, API quản trị và guard request cũ |
| calls | `callService`, `groupCallService`, `callApi`, `phoneEvents` | Gọi, nghe, cúp, hội nghị và callback SDK |
| audio | `audioService`, `wazoPhone` | Âm báo, thiết bị mic/loa, remote stream và auto-hold SDK |
| realtime | `wazoEvents`, `wazoEventHandler` | Socket, reconnect, presence và xử lý envelope trực tiếp từ WebSocket (đã bỏ `eventBus.js`) |
| data | `contactService`, `callGroupsService`, `historyService`, `releaseService` | Danh bạ, nhóm gọi đã lưu, lịch sử CDR và kiểm tra cập nhật APK |
| common | `smartCallApi`, `loggerService` | Gọi API backend cùng origin và ghi log ra console |

`index.js` và `createServices.js` vẫn ở gốc `services`. Không thêm index trung gian cho từng nhóm; import trỏ thẳng file cần dùng. Nhóm `realtime` quản lý sự kiện WebSocket; `phoneEvents` thuộc `calls` vì đó là callback thoại của SDK. `wazoPhone` thuộc `audio` vì nó giữ thiết bị, stream và cách xử lý auto-hold, không tạo phiên xác thực.

## 4 Từ khi mở URL đến khi thấy trang

1. `frontend/index.html` tải `/src/main.js`.
2. `main.js` tạo ứng dụng Vue, cài router và chờ `router.isReady()` rồi mount `App.vue` (không còn import `assets/main.css`).
3. `services/index.js` sử dụng `createServices` để tạo các instance. SDK thật chỉ được lắp ở điểm này.
4. `router/index.js` chọn `CallbackView` (`/callback`), `CallsView` (`/calls`), `AdminView` (`/admin`) hoặc `DownloadView` (`/download`). Các liên kết cũ `/call-groups` và `/history` chuyển đến `/calls?tab=groups` và `/calls?tab=history`. Đường dẫn `/` và các đường dẫn không khớp chuyển về `/calls`. `App.vue` gom `/callback`, `/download` và `/admin` vào `isStandalonePage` để render độc lập, không bọc khung `AppHeader`/`AppSidebar` và không tự kích hoạt `restoreSession()` hoặc `prepareUnauthenticatedLogin()`.

Trong `AdminView.vue`, nút làm mới danh bạ nằm trong `DirectoryPanel` cạnh ô tìm kiếm hoặc bộ lọc bộ phận. Icon cạnh hai tab Chờ phê duyệt và Đã phê duyệt gọi `refreshApprovals()` để cập nhật danh sách và số đếm mà vẫn giữ tab đang mở. Màn `!adminUser` khi chưa đăng nhập không còn nút bấm Đăng nhập Single ID thủ công (tự chuyển hướng `/api/admin/sso/login` khi nhận `ADMIN_SINGLE_ID_REQUIRED` và giữ hộp lỗi `loginError` nếu bị từ chối).

Thanh quản trị lấy `name`, `department` và `email` từ `/api/admin/me` qua `adminApi.js`. `UserAvatar` tìm ảnh theo email và hiển thị chữ viết tắt khi ảnh không tải được. Phiên được tạo trước khi lưu hồ sơ Single ID vẫn hiện email cho đến lần đăng nhập kế tiếp.

### Quản lý tài khoản và phát hành APK trong Admin

Trong Admin, tab Tìm kiếm có nút Thêm người dùng và icon xóa trên từng kết quả. `AdminView.vue` quản lý form và giữ UUID kèm site khi mở xác nhận. `adminApi.js` gửi `POST /api/admin/users` hoặc `DELETE /api/admin/sites/{site}/users/{uuid}` với cookie phiên quản trị và CSRF. Khi server báo thành công, View làm mới danh bạ và danh sách phê duyệt. Nếu lỗi giữa chừng, giữ thông tin xác nhận để Admin có thể thử lại.

Trong Admin, View phát toast sau khi nhận xác nhận thành công. Cảnh báo lỗi vẫn nằm trong biểu mẫu hoặc tab để hỗ trợ thử lại. Console gửi `history_page` khi đọc danh sách Phê duyệt và Chuyển site để nhận toàn bộ hàng chờ, tối đa 20 bản ghi lịch sử của trang đang xem và tổng số bản ghi lịch sử. `AdminHistoryPager` chỉ phát yêu cầu đổi trang sang View.

`AdminHistorySearch` chỉ xuất hiện ở **Đã phê duyệt** và **Đã xử lý**. Sau khi ngừng gõ 300 ms, View gửi `history_query` từ trang đầu để PostgreSQL tra email, tên hoặc mã nhân viên trước khi đếm và phân trang. Bộ lọc site vẫn áp dụng và hàng chờ không bị lọc theo từ khóa lịch sử. `SearchInput.vue` dùng chung cho Danh bạ, nhóm gọi, Lịch sử và Admin. Nút X trong ô xóa từ khóa và trả focus để tiếp tục gõ.

Tab **Sự cố** gọi `GET /api/admin/incidents` qua `adminApi.js`. Admin và Super Admin xem cùng dữ liệu đã lọc. `AdminView` sở hữu trạng thái lọc, phân trang và hủy request khi đổi phiên. `AdminIncidentsPanel` hiển thị thời gian UTC+7, mã tra cứu, trạng thái HTTP và hướng xử lý bằng bản dịch tương ứng. Lỗi chuyển site dở có lối sang tab Chuyển site để mở yêu cầu và thử lại.

Ô mã Sự cố tự tìm với site, nhóm và thời gian đã áp dụng. Bấm **Lọc** để dùng các lựa chọn mới trong form. Cả hai thao tác bắt đầu lại từ trang đầu.

Backend chuẩn hóa sự cố trong `incidents.py`, sinh `X-Request-ID` ở đầu request và giữ lỗi gốc khi ghi sự cố thất bại. Web đã có phiên Single ID ghi mã mic, loa và kết nối vào `POST /api/auth/incidents`. Các endpoint public Android giữ nguyên định dạng. Log proxy hoặc sự cố xảy ra khi Web mất mạng hoàn toàn vẫn cần kiểm tra tại hạ tầng hoặc nhật ký trình duyệt.

Chi tiết sự cố hiển thị email từ phiên hoặc payload Android đã xác minh, hay UUID tài khoản nếu đăng nhập bằng token tổng đài. Nếu chưa xác thực được tài khoản hoặc bản ghi cũ không có dữ liệu này, giao diện hiện **Không xác định**. `/api/v1/avatar` vẫn trả ảnh và mã HTTP như cũ, nhưng lỗi từ route này không được ghi vào tab Sự cố.

Tab **Phiên bản App** (`#admin-tab-releases`) dùng component `AdminReleasesPanel.vue` hiển thị form phát hành APK (nhập `versionCode`, `versionName`, ghi chú, cờ `forceUpdate`, chọn tệp `.apk` qua `shallowRef`, thanh tiến trình `%`), thẻ `API Check Update` sao chép endpoint + preview JSON thực tế từ `/api/v1/check-update` (`releaseService.js`) và bảng lịch sử 5 cột với nút tải/xác nhận xóa tại chỗ. `AdminView.vue` gọi `fetchAdminReleases()`, `uploadAdminRelease()` (stream nhị phân qua `XMLHttpRequest` kèm `X-CSRF-Token`) và `deleteAdminRelease()` trong `adminApi.js`, đồng thời kiểm tra ACK (`result?.release?.id`, `result?.deleted === true`) và dọn `AbortController`/timer khi rời màn quản trị. Trang công khai `/download` (`DownloadView.vue`) đọc trực tiếp `fetchLatestAppRelease()` từ `releaseService.js` để hiển thị phiên bản mới nhất, kích thước, ngày phát hành, ghi chú cập nhật và nút tải APK mà không cần đăng nhập SSO.

### Thêm hoặc sửa chữ hiển thị

SmartCall dùng Vue I18n với [tiếng Việt](../frontend/src/locales/vi.json), [tiếng Anh](../frontend/src/locales/en.json) và [tiếng Hàn](../frontend/src/locales/ko.json). Cả ba file có cùng cây key. Muốn sửa một bản dịch, tìm key ở màn hình rồi sửa nội dung của key đó trong file ngôn ngữ tương ứng. Ví dụ, nhãn nút chọn ngôn ngữ dùng `t('common.language')`. Nút chọn lưu lựa chọn trong trình duyệt và cập nhật các chữ đang hiển thị.

`LanguageSelector.vue` là bộ chọn dùng chung. Màn chọn site, màn xử lý Single ID, hộp thoại phiên bị thay thế và hai trạng thái của trang Admin đặt nút ở bên phải. Trong các màn sau đăng nhập, `AppHeader.vue` đặt nút giữa thông tin tài khoản và Cài đặt. Menu mở xuống dưới, căn phải theo nút và đóng khi chọn xong, bấm Escape hoặc chuyển ra ngoài.

Khi đặt trên thanh nền tối, truyền prop `dark` cho `LanguageSelector`. Nếu bỏ prop, nút và menu dùng tông sáng phù hợp với màn đăng nhập, callback và tải ứng dụng. Sửa màu chung của header Web, Admin và sidebar trong [`assets/shell-theme.css`](../frontend/src/assets/shell-theme.css).

Khi trình duyệt chặn popup xác nhận chứng chỉ, màn chọn khu vực và callback Single ID hiện liên kết **Mở trang xác nhận chứng chỉ**. Liên kết dẫn đến tổng đài của khu vực đang chọn để trình duyệt có thể xác nhận kết nối.

Khi phiên Web bị thay thế, `App.vue` hiện hộp thoại với **Đăng nhập lại** để tiếp tục qua Single ID theo khu vực đã lưu, hoặc **Chọn lại khu vực** để quay về `SiteSelectorShell`. Màn chọn khu vực tự tải lại danh sách và chờ người dùng bấm tiếp tục trước khi kiểm tra TLS và bắt đầu Single ID.

Trong `/admin`, `AdminAccountsPanel.vue` hiển thị form thêm tài khoản (chấp nhận email đầy đủ hoặc tên trước `@` khi chỉ cấu hình một domain) và danh sách quyền hiện có. Component phát sự kiện thêm hoặc xóa sau bước xác nhận tại chỗ. `AdminView.vue` giữ dữ liệu theo phiên và gọi `adminApi.js`. Backend kiểm tra lại vai trò `super_admin` dưới khóa bảng PostgreSQL rồi mới thêm hoặc xóa dòng trong `admin_users`.

1. Đặt key theo chức năng đang có, chẳng hạn `admin.*`, `site.*` hoặc `app.*`. Thêm cùng key vào cả ba file. Dùng tên thể hiện ý nghĩa để tìm được chỗ sửa ngay cả khi câu dịch đổi.
2. Trong Vue, gọi `t(key)` ở template hoặc computed, kể cả với `placeholder`, `title` và `aria-label`. Câu có dữ liệu động dùng `t(key, { site: siteLabel })` và giữ cùng tham số `{site}` ở ba bản. Tên nhân viên, email và tên bộ phận lấy từ nguồn dữ liệu giữ nguyên giá trị.
3. Khi service cần đưa lỗi lên giao diện, trả lỗi có key và tham số bằng `localizedError()`. Với lỗi phía FastAPI, dùng `translateError()` để dịch theo `detail.code`. Log kỹ thuật có thể giữ nội dung để chẩn đoán. Dùng `languageTag.value` cho phần định dạng ngày giờ theo lựa chọn hiện tại.
4. Chạy `npm run check:i18n` từ thư mục `frontend`. Lệnh sẽ báo thiếu hoặc thừa key giữa ba file, khác tham số nội suy, lỗi cú pháp Vue I18n và chữ viết trực tiếp trong template.
5. `App.vue` quản lý `AppHeader`, `AppSidebar`, `KeepAlive`, `SettingsModal` và `IncomingCallModal`. Khi chưa đăng nhập hoặc bị thu hồi phiên, `App.vue` ẩn layout riêng tư và điều hướng qua Single ID (`authService.beginSingleIdLogin()`).
6. View tải dữ liệu qua service và truyền dữ liệu cho component. Service đổi state; Vue vẽ lại phần phụ thuộc.

```mermaid
flowchart LR
  URL[URL] --> Router[router/index.js]
  Router --> View[View]
  View --> Component[Component hiển thị]
  Component -->|phát sự kiện| View
  View --> Service[Service nghiệp vụ]
  Service --> Wazo[Wazo SDK hoặc HTTP]
  Wazo -->|kết quả / sự kiện| Service
  Service --> State[State reactive]
  State --> Component
```

Ví dụ ở `CallsView`: `DialerPanel` phát `dial`; View gọi `callService.startCall`. `ActiveCallPanel` phát `mute`/`hangup`/`add-participant`. `DirectoryPanel` phát `call`/`remember`/`favorite`/`clear-search`/`clear-recent`. `AddParticipantModal` nhờ View tải Yêu thích khi ô tìm kiếm trống. Khi nhập từ ba chữ số, hộp thoại tìm riêng theo phần máy lẻ qua `/api/directory/contacts` với `field=extension_contains`. Kết quả chứa máy lẻ đầy đủ để mời đúng người. Không component con nào trong luồng này tự tạo token, URL hoặc socket.

Ứng dụng là Web SPA dùng chung `smartcall_client_id` trong `localStorage` giữa các tab cùng trình duyệt để khớp với cơ chế refresh token. State module trong RAM thuộc runtime của từng tab.

## 5 Đăng nhập khôi phục phiên và đăng xuất

### Người dùng thao tác ở đâu

Web hiện chỉ dùng **Single ID SSO** (`LoginView.vue` đã gỡ bỏ). Khi người dùng mở `/calls` mà chưa có phiên hợp lệ, `App.vue` hiển thị khung chờ SSO và tự gọi `authService.beginSingleIdLogin()` để chuyển sang `/api/auth/login`.

Sau khi IdP xác thực xong, trình duyệt quay về `/callback` (`CallbackView.vue`). Trang này kiểm tra hồ sơ từ `GET /api/auth/user_info`, yêu cầu backend cấp phiên Wazo qua `POST /api/auth/wazo-session`, hoàn tất `authService.completeSingleIdLogin()`, xử lý bước xác nhận chứng chỉ Wazo nếu trình duyệt chưa tin cậy HTTPS tổng đài, rồi chuyển về `/calls`.

### AuthService thực hiện những bước nào

1. Gọi `logout` để vô hiệu scope cũ và dọn state; đợi SDK cleanup đã được ghi nhận.
2. `initializeAuthentication` cấu hình SDK bằng client ID (`smartcall_client_id` dùng chung các tab trong `localStorage` qua `getOrCreateBrowserClientId()`) và host.
3. `validateSdkSession` / `authenticateCredentials` đi qua `SdkAuthenticationGate` để tuần tự hóa thao tác SDK. Thời gian chờ ở Web được giới hạn, nhưng khóa SDK vẫn được giữ đến khi request và cleanup thật sự kết thúc.
4. Khi có session, kiểm tra context còn đúng; lấy token, refreshToken, UUID và thông tin SDK.
5. `synchronizeUserProfile` gọi `GET /api/confd/1.1/users/{uuid}` (và `ensureProfileEmail` nếu cần), rồi `mapUserProfile` ghép thông tin SDK/Confd/Single ID thành hồ sơ Web trong `userSessionState`.
6. Nạp lại lịch sử, thực hiện cơ chế thu hồi phiên thiết bị khác khi đủ dữ liệu, mở `EventConnection` và yêu cầu `CallService.connect`.
7. Gửi presence `available`, tạo session health timer rồi trả session cho caller.

SDK Auth tự thực hiện thêm các bước HTTP bên trong thư viện. Không nên coi `sdk.Auth` là API giả lập chỉ trả token. Nó cũng có state, nạp hồ sơ và quản lý kết nối SDK.

### Server và SDK trả dữ liệu ra sao

Với raw token response kiểu Wazo mà SDK xử lý, những trường quan trọng có dạng:

```json
{
  "data": {
    "token": "<access-token>",
    "refresh_token": "<refresh-token>",
    "session_uuid": "<session-uuid>",
    "metadata": { "uuid": "<user-uuid>" }
  }
}
```

SDK chuyển raw response thành Session có các thuộc tính như `token`, `uuid`, `profile` và các phương thức như `primaryNumber()`. Đây không còn là JSON thuần. `AuthService` dùng Session đó; `userSessionState` chỉ giữ hồ sơ đơn giản cho Vue.

`mapUserProfile` ưu tiên UUID từ session, máy lẻ từ `primaryNumber` hoặc Confd lines, tên từ profile SDK/Confd và phòng ban từ các trường đã hỗ trợ. Không có máy lẻ thật thì giá trị model có thể rỗng; không tự thêm số mẫu để biến thành người dùng hợp lệ.

### Khôi phục và làm mới

`App.vue` gọi `restoreSession` khi cần khôi phục token đã lưu. `AuthService` kiểm tra hồ sơ Single ID (`getSingleIdProfile()`) và dùng SDK `validateToken`. Nếu token cũ không dùng được và có `refreshToken`, `refreshAccessToken` gọi `POST /api/auth/0.1/token` với `client_id` (lấy từ `this.clientId || this.getOrCreateBrowserClientId()`), `refresh_token` và `expiration`; sau đó xác minh lại. Khi khôi phục thất bại (kể cả khi `sdkAuthentication.isAuthenticationPending` đang giữ lock), `restoreSession` chờ `this.logout()` hoặc `this.singleIdLogoutPromise` hoàn tất `POST /api/auth/logout` trước khi `App.vue` chuyển hướng sang `/api/auth/login`.

`verifySessionHealth` dùng `HEAD /api/auth/0.1/token/{token}`. Các timer kiểm tra có thể phát hiện token hết hạn. Sự tồn tại của timer không bảo đảm mọi trường hợp mất mạng/thu hồi đã được xử lý hoàn chỉnh.

### Logout và những điều cần nhớ

`logout()` dọn token/UUID/`smartcall_client_id`/các cache phiên trong RAM, gọi `POST /api/auth/logout` (có `X-CSRF-Token`, đã gỡ luồng `idp-logout`), ngắt thoại/socket và tăng epoch của `sessionScope`. `localStorage` chỉ giữ thông tin phiên kỹ thuật và lựa chọn thiết bị âm thanh cục bộ (`smartcall_selected_mic`, `smartcall_selected_speaker`).

`sessionScope` là cơ chế chống kết quả cũ ghi vào phiên mới. Nếu phiên A đang tải dữ liệu rồi phiên B đăng nhập, tác vụ của A không được phép cập nhật state của B. Cơ chế kiểm tra cả trước/sau request và sau khi đọc body JSON.

`SdkAuthenticationGate` chặn đăng nhập mới khi request SDK cũ còn chạy; kết quả muộn phải cleanup trước khi mở khóa. Nếu SDK treo hoặc cleanup lỗi, người dùng phải chờ hoặc tải lại trang. `handleSessionRevocation` dọn phiên qua `logout` và `App.vue` gỡ UI riêng tư ngay. Chi tiết kiểm chứng nằm ở [VERIFICATION.md](refactor/VERIFICATION.md).

## 6 Danh bạ presence tìm kiếm và yêu thích

Bấm vào avatar đã tải để xem ảnh lớn. `UserAvatar` mở hộp thoại và mới yêu cầu biến thể `xl`. Nếu biến thể đó thiếu, component thử `lg` rồi dùng ảnh thu nhỏ. Phím Escape, nút đóng và bấm ngoài hộp thoại đều đóng ảnh. Helper `buildAvatarUrl()` tạo URL cùng origin `/api/v1/avatar` cho các kích thước ảnh.

`ContactService.listPublishedContacts()`, `listDepartments()` và tra UUID thông thường để backend chọn cùng một nguồn. Với nguồn nội bộ PostgreSQL, mỗi lượt tìm hoặc mở danh sách người của một bộ phận đọc mới và lọc ngay trong SQL. Menu tên bộ phận vẫn dùng snapshot. Khi bấm sao trên liên hệ trả từ PostgreSQL, ContactService đọc đúng nguồn Dird theo UUID người dùng để lấy ID bản ghi trước khi gửi yêu cầu ghi. Nếu tra không ra bản ghi xác định được, Web báo lỗi và giữ trạng thái Yêu thích hiện tại. Bước kiểm tra máy lẻ và presence trước khi gọi vẫn do Dird và Chatd xử lý.

Trong danh bạ Web, sự kiện Chatd theo UUID cập nhật màu chấm và nút gọi trên thẻ đang mở. Xanh dương là đổ chuông, đỏ là đang gọi, xanh lá là trực tuyến và xám là ngoại tuyến hoặc chưa xác minh. Trang Admin giữ chấm xanh/xám để biểu thị kết nối.

**Đường đọc UI hiện tại:** `CallsView` tải danh bạ/yêu thích và xử lý lệnh; `DirectoryPanel` giữ tab (Tất cả, Yêu thích, Bộ phận, Gọi nhóm), bộ lọc và điều khiển thông qua composable `useDirectoryResults`; `ContactCard` hiển thị một người (`UserAvatar` + `ContactPresenceDot`) và phát sự kiện. Hai component nhận dữ liệu/hàm tải qua props, không đọc service hoặc token trực tiếp.

### Cách dùng trên giao diện

Vào Gọi điện và Danh bạ ở `/calls`. Người dùng có thể tìm theo tên/máy lẻ/mã nhân viên/email, lọc bộ phận, xem Yêu thích theo trạng thái trực tuyến/ngoại tuyến, đánh dấu yêu thích hoặc bấm gọi. `ContactService` phục vụ cho `CallsView`, `CallGroupsView` và làm giàu dữ liệu `CallHistoryPanel` nên nằm ở `services/data/contactService.js`.

Danh sách Liên hệ gần đây lưu tối đa 10 mục theo host, tenant và tài khoản. Khi vào danh sách hoặc quay lại cửa sổ, `DirectoryPanel` phát `refresh-recent`, `CallsView` gọi `ContactService.refreshRecentContacts()` để xác minh một lô UUID qua `/api/directory/members`. Sau phản hồi hợp lệ, mục mất máy lẻ hoặc rời site bị gỡ khỏi `localStorage`. Lỗi đọc không làm mất danh sách đang có.

Tab Yêu thích cũng xác minh UUID qua `/api/directory/members` sau khi đọc danh sách Dird. Tab làm mới khi mở hoặc khi cửa sổ được lấy lại focus. `ContactService.verifyFavoriteContacts()` bỏ mục nội bộ đã mất máy lẻ hoặc rời site khỏi kết quả hiển thị và dùng máy lẻ mới nếu UUID vẫn còn. Các mục cá nhân và mục Dird không có UUID vẫn theo luồng cũ.

`CallsView` truyền `loadDirectoryContacts`, `loadDepartments`, `refreshVisiblePresence` và `hydrateMissingDirectoryContacts` vào `DirectoryPanel` (với `useDirectoryResults`). Cả `ContactService.hydrateContactsByUuid()` và `CallsView.hydrateMissingDirectoryContacts()` kiểm tra `(!email || !dept)` để bổ sung đầy đủ cả email lẫn bộ phận qua `/api/directory/members` khi cache còn thiếu một trong hai trường.

### Đường đi của dữ liệu danh bạ

Luồng hiện hành gửi truy vấn qua FastAPI (`smartCallApi.js`) để đọc danh bạ toàn nguồn theo quyền token:

1. `listPublishedContacts` gọi `GET /api/directory/contacts`, `listDepartments` gọi `GET /api/directory/departments`, còn `listFavorites` kết hợp `GET /api/dird/0.1/directories/favorites/default` với `hydrateContactsByUuid()` (`GET /api/directory/members?ids=...`).
2. `ContactService` vẫn hỗ trợ đọc/tra cứu Dird trực tiếp cho nhánh tương thích và xác minh chủ máy lẻ trước khi gọi (`getOrLookupContact`): kiểm tra `sources?backend=wazo`, `contacts`, hoặc `directories/lookup/default?term=...`.
3. `mapDirectoryContacts` chuẩn hóa response thành model thống nhất (giữ cả `email`, `dept`, `departmentState`).
4. `refreshDirectoryPresence` / `loadPresencesForContacts` đọc trạng thái theo lô từ Chatd và cập nhật qua WebSocket.
5. `_mergeContactFields()` hợp nhất email/bộ phận mới và xóa cờ `departmentState === 'empty'` cũ khi bổ sung được `dept`.

Dird có thể trả items hoặc bảng column_types/results. Mapper tồn tại để CallsView không phải biết cả hai schema.

```json
{
  "items": [{
    "uuid": "u-peer",
    "id": "contact-42",
    "firstname": "An",
    "lastname": "Nguyễn",
    "exten": "4321",
    "department": "Kỹ thuật"
  }]
}
```

Sau mapper, phần UI đọc các tên thống nhất:

```json
{
  "id": "u-peer",
  "rawId": "contact-42",
  "uuid": "u-peer",
  "name": "An Nguyễn",
  "number": "4321",
  "dept": "Kỹ thuật",
  "status": "offline",
  "isFavorite": false
}
```

status offline ở bước mapping là giá trị khởi tạo. Presence sẽ được ghép sau, không phải mapper đã gọi mạng để biết người đó offline.

### Presence thay đổi bằng hai con đường

GET /api/chatd/1.0/users/presences?user_uuid=... lấy trạng thái theo lô. ContactService còn poll khoảng 10 giây và nhận window event wazo-presence-updated do handler WebSocket phát. updateSinglePresence đổi đúng liên hệ trong state.

Presence là tín hiệu hiện thời, không phải khóa bảo đảm người nhận sẽ rảnh tới lúc SIP kết nối. UI dùng nó để hướng dẫn/chặn một số thao tác; tổng đài vẫn quyết định kết quả thật của cuộc gọi.

### Đánh dấu yêu thích

Khi mở màn gọi, Web tải danh sách Yêu thích để đồng bộ dấu sao của mục Gần đây ngay trên tab Tất cả. Các thẻ liên hệ và nút gọi vẫn dùng được trong lúc chờ. Nút sao chỉ thao tác sau lượt tải đầu tiên để tránh gửi lệnh ngược với trạng thái thực tế.

`CallsView` gọi `ContactService.toggleFavorite()`. Service xác định nguồn và ID liên hệ, rồi gửi `PUT` để thêm hoặc `DELETE` để bỏ tại `/api/dird/0.1/directories/favorites/{source}/{contactId}`. `404` có thể dẫn tới thử nguồn khác nếu đã có định danh phù hợp. Với cả hai thao tác, `409` kích hoạt một lượt đọc `/api/dird/0.1/directories/favorites/default` để Web đối chiếu cặp nguồn và ID.

Trạng thái thay đổi khi thao tác ghi thành công hoặc lượt đọc xác nhận đúng kết quả mong muốn. Nếu lượt đọc lỗi hay chưa xác nhận được, Web giữ dấu sao. `pendingFavorites` gộp các lượt bấm trùng trên cùng liên hệ. Mô hình liên hệ giữ `id`, `rawId` và `uuid` để đối chiếu ID bản ghi nguồn với UUID tài khoản.

## 7 Gọi một người từ lúc bấm nút đến khi nghe âm thanh

**Luồng chính sau khi tách UI:** DialerPanel → CallsView.handleDial → CallService.startCall → placeSdkCall/requestSdkCall → SDK Phone.call. Khi nghe máy: SDK ON_CALL_ACCEPTED → phoneEvents.createCallAcceptedHandler → kiểm tra SIP ID → callState.activeCall → ActiveCallPanel.

`ActiveCallPanel` hiện avatar và tên của mình và người đối thoại khi gọi 1–1. Khi gọi nhóm, panel lấy `groupConnectedExtensions` để hiện tối đa bốn ô. Từ năm người trở lên, hàng hiện ba avatar và nút `+N` mở danh sách đầy đủ. `groupPendingExtensions` chỉ dùng cho dòng đang mời. `CallsView` tra bổ sung tên và email qua ContactService khi thành viên mới kết nối. Part của người gọi nằm trong popup cuộc gọi đến.

Event tới trước Promise call được giữ tạm và chỉ phát lại khi SIP ID khớp kết quả thật. Event của cuộc gọi cũ không được đổi session/timer của cuộc gọi mới. Hộp thoại AddParticipantModal giữ lựa chọn tạm và phát confirm; GroupCallService quyết định gọi trực tiếp hay ủy quyền; View chỉ chuyển lựa chọn và hiển thị lỗi.

### Các điểm bắt đầu

Người dùng nhập số trên `DialerPanel`, bấm nút gọi ở liên hệ trong `DirectoryPanel`, gọi nhóm đã lưu ở `CallGroupsView` hoặc bấm gọi lại ở `CallHistoryPanel`. Khi gọi lại, `CallHistoryPanel` phát số và UUID dự kiến cho `CallsView` để chạy cùng lệnh quay số với bàn phím. Các liên kết hiện có với `number` và `autocall` vẫn do `CallsView` xử lý.

Để nhận banner khi đang dùng tab khác, thu nhỏ Chrome/Edge hoặc làm việc ở ứng dụng khác trên Windows, bật **Thông báo cuộc gọi trên Windows** trong Cài đặt và cấp quyền cho trang. `useIncomingCallNotification` đọc cuộc gọi đang đổ chuông từ App và gửi thông báo qua `frontend/public/incoming-call-worker.js` hoặc hiện trực tiếp từ tab nếu worker chưa chạy. Bấm banner chỉ đóng thông báo. Người dùng tự quay lại SmartCall để nghe hoặc từ chối trong `IncomingCallModal`. Trang triển khai cần HTTPS và phục vụ `incoming-call-worker.js` như tệp JavaScript tĩnh cùng origin. SmartCall cần còn mở và còn kết nối cuộc gọi.

`DialerPanel` nhận `modelValue`/`contact`/`isCalling`/`isDialing` qua props. Khi bấm phím, nó emit `digit`; khi bấm Gọi, nó emit `dial`. `CallsView` nhận sự kiện và `handleDial` gọi `callService.startCall(targetExtension)`. Service gọi là nơi kiểm tra nghiệp vụ cuối cùng.

Khi người dùng ngừng gõ khoảng 300 ms, `CallsView` tra đúng máy lẻ qua `ContactService`, kể cả khi người nhận nằm ngoài trang danh bạ đang mở. Bàn phím, danh bạ và modal mời người dùng chung chấm xanh khi đã xác nhận liên hệ đang kết nối (kể cả khi đang bận ở cuộc gọi khác). Chấm xám dùng khi ngoại tuyến hoặc khi chưa xác nhận được kết nối.

Khi bấm Gọi, `CallService` đọc lại máy lẻ từ Dird. Nếu người dùng gọi từ thẻ liên hệ hoặc lịch sử có UUID và số vừa đổi chủ, Web yêu cầu chọn lại trước khi gửi SIP. Khi gọi nhóm, A vẫn là host. Nếu SIP xác nhận nhánh đầu kết thúc trước lúc mời xong, dịch vụ giữ các lời mời còn lại và chuyển sang nhánh đã mở khi có thể.

### Các bước của startCall

1. Chuẩn hóa máy lẻ; chặn số rỗng, gọi chính mình, cuộc gọi đang hoạt động hoặc thao tác trùng.
2. Tìm contact trong cache hoặc qua `getOrLookupContact`. Giữ khóa `dialing` trong lúc lookup còn chờ.
3. Với gọi một người, `CallService` đọc presence mới của người nhận trước khi gửi lệnh SIP. Nếu thiếu dữ liệu hoặc đọc thất bại thì báo chưa xác minh được trạng thái. `callPolicy` chặn người đang bận (`busy`, `talking`, `holding`), đang đổ chuông (`ringing`, `progressing`) hoặc ngoại tuyến (`offline`, `unavailable`); trạng thái Không làm phiền (`dnd` / `do_not_disturb` và icon `'status-busy'`) đã được gỡ bỏ hoàn toàn khỏi Web nên `contactService.statusOf()` chỉ trả `online`, `away`, `busy`, `ringing` hoặc `offline`.
4. Kiểm tra thiết bị phù hợp nếu API trình duyệt có hỗ trợ, rồi kiểm tra lại context/thế hệ.
5. Tạo `activeCall` cục bộ với `callId` của Web, thông tin người nhận, `direction: 'outbound'` và `status: 'ringing'`.
6. Bật âm ringback, gọi `placeSdkCall`. Hàm này dùng `sdk.Phone.call(extension, false)`, tức không bật camera.
7. Nhận SDK session và gắn vào `activeCall` nếu vẫn là lượt gọi đó. Kết quả `success` của lệnh chưa đồng nghĩa bên kia đã nghe máy.

`CallService.connect` đăng ký callback với SDK trước/sau bước kết nối để không bỏ lỡ `ON_REGISTERED` phát sớm. Có token đăng nhập nhưng chưa `ON_REGISTERED` thì Header chưa được báo SIP sẵn sàng.

### Kết quả không chỉ là một response JSON

`sdk.Phone.call` trả session để điều khiển nhánh gọi. Sau đó SDK phát các sự kiện như `ON_PROGRESS`, `ON_CALL_ACCEPTED`, `ON_CALL_FAILED`, `ON_CALL_ENDED`. `phoneEvents.js` tạo các callback; `CallService` gắn/gỡ chúng.

| Tín hiệu hoặc state | Web làm gì |
| --- | --- |
| `ON_REGISTERED` | `callState.isRegistered = true` |
| `ON_PROGRESS` | Giữ trạng thái đổ chuông nếu chưa `connected` |
| `ON_CALL_ACCEPTED` | Gắn session, chuyển `connected`, đặt `startTime`, chạy đồng hồ |
| `ON_CALL_FAILED` hoặc `REJECTED` | Kết thúc nhánh/cuộc gọi theo lý do |
| `ON_CALL_ENDED` | Chạy cleanup và ghi lịch sử tạm |

`PhoneAdapter` hỗ trợ gắn remote `MediaStream` vào audio element dự phòng và áp dụng mic/loa đã chọn. `MediaStream` là luồng âm thanh sống, không phải file JSON hoặc bản ghi âm.

### Gọi đến và nghe máy

`ON_CALL_INCOMING` đi vào `createCallIncomingHandler`, lấy tên và phòng ban đang có rồi ghi `callState.incomingCall`. Nếu thiếu hồ sơ, handler tra máy lẻ hoặc nạp theo UUID và chỉ bổ sung kết quả cho đúng cuộc gọi. `App.vue` đọc state này và mở `IncomingCallModal` ở mọi trang đang đăng nhập. Popup hiện Part nếu có dữ liệu và dọn `ringTimer` cùng chuông khi đóng hoặc unmount.

Nghe máy và Từ chối nằm trong popup của trang SmartCall. Khi đang ở tab khác, người dùng quay lại tab SmartCall để thao tác.

Bấm Nghe máy phát `accept` từ modal để `App.vue` gọi `acceptIncomingCall`. `PhoneAdapter` thử mở đúng mic đang chọn rồi dừng ngay các track trước khi giao thiết bị cho SDK. Khi kiểm tra thất bại, `CallService` lưu key lỗi vào `incomingCall` để popup hiện hướng xử lý trong thời gian cuộc gọi còn đổ chuông. Kiểm tra thành công và đúng phiên thì `CallService` dựng `activeCall` với `status: 'answering'`, xóa `incomingCall` và chờ SDK accept. Chỉ khi SDK xác nhận kết nối, handler mới chuyển `connected` và chạy thời gian đàm thoại. Lỗi mic đã xác định sau khi SDK đóng popup được báo bằng toast nếu vẫn thuộc lần nghe máy đó.

Bấm Từ chối hoặc hết thời gian đổ chuông đi qua `rejectIncomingCall` / `missIncomingCall` và cleanup (`CallService` xóa `incomingCall`/`currentCallSession` rồi phát `playCallEndedTone()` một lần duy nhất; modal chỉ dừng chuông đến và timer). Nếu đang bận, `rejectBusyIncomingCall()` gọi `callSession.reject()` hoặc trực tiếp `sdk.Phone.reject(callSession)` (không gọi `callService.rejectSdkCall()` để tránh tắt âm chờ hoặc ngắt cuộc gọi đi đang hoạt động) và ghi CDR nhỡ.

### Tắt microphone, khóa bàn phím số và cúp máy

Trong cuộc gọi 1–1 đã kết nối, `useCallAudioActivity` đọc thống kê âm thanh của phiên SIP qua `CallService`. Viền avatar mình báo có mức tiếng từ mic gắn với luồng gửi. Viền avatar bên kia báo có mức tiếng ở luồng nhận. Hai dấu hiệu phản ánh tín hiệu trên máy đang xem, việc đầu bên kia nghe được còn cần kiểm chứng trên máy của họ. Khi chuyển sang hội nghị, tab chạy nền hoặc rời màn gọi, Web dừng lấy mẫu.

`toggleMute` đổi trạng thái microphone qua SDK. Khi đang quay số hoặc đã có cuộc gọi, `CallsView` khóa ô nhập, phím số, nút xóa và nút gọi. Sau khi cuộc gọi kết thúc, phím số dùng lại để nhập máy lẻ và phát âm phản hồi cục bộ.

hangupCurrentCall ra lệnh cúp và finalizeCallTermination điều phối kết thúc nhánh, ghi CDR tạm, dừng đồng hồ/âm thanh, xử lý hội nghị và xóa state cần thiết. Hàm finalize hiện còn lớn nên khi sửa phải đọc đủ nhánh host/member/secondary leg, không chỉ đoạn cuối xóa activeCall.

Hiện accepted handler còn thiếu đối chiếu danh tính cuộc gọi trong một số thứ tự sự kiện. Việc mô tả luồng chuẩn ở đây không có nghĩa mọi race của luồng đã được sửa.

## 8 Gọi nhóm và vì sao có service riêng

Tab **Gọi nhóm** trong **Gọi điện & Danh bạ** hiển thị nhóm đã lưu và các thao tác Gọi, Sửa, Xóa. Tạo và sửa mở popup với ô tên và bộ chọn thành viên. Danh sách người đã chọn giữ nguyên khi đổi từ khóa. Xóa mở popup xác nhận đúng tên nhóm. Backend xác nhận thành công thì popup đóng, danh sách cập nhật ngay trong tab và toast hiện kết quả. Lỗi thao tác hiển thị trong popup để thử lại. URL cũ `/call-groups` chuyển về tab này.

Ô **Tìm theo tên nhóm** lọc ngay danh sách nhóm đã tải, hỗ trợ gõ tiếng Việt không dấu. Ô tìm đồng nghiệp trong popup tiếp tục phục vụ việc chọn thành viên. Sau khi tạo nhóm thành công, tab xóa từ khóa để hiện nhóm vừa tạo.

Tên lớp hiện tại là GroupCallService, nằm trong services/calls/groupCallService.js. Gọi nhóm không tạo thêm một ứng dụng hoặc một SDK thứ hai. Service này phối hợp với CallService và CallControlApi để quản lý các nhánh thoại/hội nghị. Event conference_deleted chỉ ngắt khi khớp ID hội nghị đang quản lý; participant_joined chỉ gắn ID khi call_id khớp nhánh server hiện tại.

Toast rời nhóm, mời không thành công, không trả lời và báo chủ phòng dùng `GroupCallService.getParticipantLabel()`. Hàm ưu tiên tên danh bạ hoặc tên đã giữ trong phiên gọi, rồi dùng máy lẻ khi chưa có tên. Các thông báo Presence vẫn gửi máy lẻ theo định dạng cũ để máy nhận tự tra tên và dịch.

### Cách người dùng khởi tạo

Người dùng chọn nhiều liên hệ trong Calls hoặc gọi các thành viên của phòng chat. View thu máy lẻ rồi gọi groupCallService.startGroupCall. Nếu chỉ còn một người hợp lệ, service có thể chuyển thành cuộc gọi một một.

GroupCallService quản lý host, danh sách máy lẻ, session nhánh phụ, timer lời mời và conference ID. CallService vẫn quản lý cuộc gọi chính, media và vòng đời dùng chung. Tách riêng giúp người sửa thao tác gọi một người không phải tìm trong toàn bộ logic hội nghị.

### Quy ước Presence giữa Web và Mobile

Khi A và B đang gọi 1–1 và mời C, D, host có thể phát `[GROUP:A:A,B][RINGING_GROUP:A:A,B,C,D]`. Các chữ A–D đại diện cho máy lẻ. `GROUP` chứa cặp đang đàm thoại hoặc thành viên đã vào hội nghị. `RINGING_GROUP` chứa danh sách đó cộng với người được mời. Web tính người đang chờ bằng phép hiệu hai danh sách trong cùng bản tin.

A và B giữ màn 1–1 kèm “Đang mời C, D”. Máy nhận lời mời chỉ dùng `RINGING_GROUP` từ đúng người gọi để hiện tiêu đề cuộc gọi nhóm. Khi C bắt máy và Calld xác nhận ghép, host phát `[GROUP:A:A,B,C][RINGING_GROUP:A:A,B,C,D]`. Nếu D từ chối hoặc hết giờ, host phát hai danh sách cùng chứa A, B, C để xóa D khỏi hàng chờ.

Màn gọi đến dùng avatar lớn cho host và avatar nhỏ cho những người khác trong `RINGING_GROUP`, bỏ máy của người đang nhận. Khi C còn đổ chuông và host mời D, màn C hiện thêm D. Khi D nhận lời mời, màn D thấy A, B, C. Danh sách này là phần xem trước, còn màn đàm thoại dùng danh sách thành viên đã xác nhận từ `GROUP`.

Màn đổ chuông giữ avatar lớn của người gọi ở trên. Hàng xem trước bên dưới dùng chung quy tắc bốn ô với màn đàm thoại. Nếu có từ năm người trong hàng, ô cuối là nút `+N` mở danh sách đầy đủ của hàng. `App.vue` nạp tên và email cho màn đổ chuông, còn `CallsView` đọc danh bạ cho cả người đang mời lẫn người đã ghép để dòng Đang mời có thể hiện tên từ sớm.

Host đợi phản hồi cập nhật Presence trước khi quay thêm nhánh SIP. Web vẫn nhận bản tin đến sau SIP. Nếu dùng bản tin đã lưu từ trước lúc SIP tới, Web kiểm tra và lưu revision theo cùng quy tắc với sự kiện WebSocket để tránh gói cũ ghi đè danh sách mới.

Khi bấm Gọi từ một nhóm đã lưu, màn của người gọi hiển thị avatar các liên hệ được mời ngay, tối đa bốn ô tính cả nút `+N` nếu cần. Viền vàng chỉ người đang chờ. Bộ đếm ở tên nhóm chỉ tính liên hệ đã kết nối. Từ chối, hết giờ hoặc rời phòng sẽ gỡ đúng avatar của người đó. Các avatar đang chờ chỉ được thêm ở phần hiển thị, nên nội dung `GROUP` gửi sang Mobile vẫn chính xác.

`GROUP_STATE` giữ mã phiên nhóm, revision và ACK đồng bộ giữa các máy Web. Web dùng `GROUP_SYNC` khi nhận cuộc gọi, khi nghe máy và khi socket kết nối lại. Host gốc mới được quay số và ghép nhánh, kể cả khi B là người bấm mời.

Khi máy nhận lỡ bản tin WebSocket, `GroupCallService.refreshIncomingGroupRoster()` gọi `ContactService.readContactPresence()` để đọc Presence của UUID chủ phòng qua Chatd. Lượt đọc chạy nền khi nhận INVITE, nghe máy hoặc kết nối lại socket và thử lại tối đa một lần. `wazoEventHandler.js` bỏ kết quả thuộc cuộc gọi đã kết thúc hoặc cũ hơn WebSocket. Nếu host phát `RINGING_GROUP` mới bỏ chính máy nhận, màn gọi đến gỡ danh sách xem trước và giữ revision mới. Host Web chờ công bố `RINGING_GROUP` trước khi gửi INVITE đầu tiên của nhóm đã lưu và trước khi quay các nhánh mời thêm.

Khi SDK báo một nhánh vừa nghe, host dùng SIP ID để chờ đúng thông tin của nhánh đó từ Calld. Nếu yêu cầu đến khi lần đồng bộ trước chưa xong thì host chạy thêm một lượt. Nếu Calld xác nhận người nghe nhưng không ghép được sau 12 giây thì Web thu hồi riêng nhánh đó. Trong lúc tạo hội nghị, sự kiện kết thúc kênh chính được giữ đến khi có kết quả, vì kênh cũ có thể đóng khi chuyển vào ConfBridge.

### Các nhánh được tạo và ghép ra sao

1. Chuẩn hóa danh sách, loại bản thân/trùng lặp và các liên hệ không khả dụng.
2. Đánh dấu người khởi tạo là host, lưu danh sách nhóm.
3. Bắt đầu nhánh đầu qua CallService.startCall.
4. Hẹn mời các nhánh còn lại bằng SDK, giữ secondaryCallSessions và timer chờ trả lời.
5. Khi có nhánh trả lời, syncActiveCallsToAdhocConference hẹn đồng bộ có debounce.
6. synchronizeActiveCalls gọi CallControlApi.listActiveCalls để lấy ID phía Calld.
7. Đối chiếu sip_call_id của session và talking_to để phân biệt nhánh host với nhánh peer.
8. Khi đủ nhánh phù hợp, POST tạo conference; sau này PUT thêm participant mới. DELETE giải tán khi kết thúc theo vai trò.

Ví dụ body mà CallControlApi.createConference gửi:

```json
{
  "host_call_id": "server-host-call",
  "participant_call_ids": [
    "server-peer-call-1",
    "server-peer-call-2"
  ]
}
```

Response code hiện đọc là object có conference_id. Nếu không có ID hoặc request lỗi, adapter trả null. addConferenceParticipant trả boolean dựa trên HTTP thành công. mergedCallIds dùng để không merge lặp các nhánh đã xác nhận.

### Những Map và Set nghĩa là gì

secondaryCallSessions ánh xạ máy lẻ sang SDK session. extensionToWazoCallIdMap ánh xạ máy lẻ sang ID nhánh server. mergedCallIds là tập ID đã ghép. Không dùng chung chúng vì một nhánh SDK và một nhánh Calld không có cùng vai trò.

Map chứa session SDK dùng shallowReactive để không bọc sâu toàn bộ object SIP. Không phải tất cả Map/Set trong group state đều tự có tính reactive sâu; cần hiểu nơi nào controller thay object, nơi nào UI thực sự đọc.

### Presence trong gọi nhóm

Các tag GROUP, ADD_REQ, NOTICE, LEFT đang được gửi qua status presence để đồng bộ/mời theo cơ chế tham khảo Android. Đây là giao thức ứng dụng đang dùng, không phải REST API quản trị hội nghị tiêu chuẩn tự cung cấp quyền.

Bản vá dùng handleGroupPresenceSignal trong services/realtime/wazoEventHandler.js để đối chiếu UUID server, peer/host và thành viên hiện tại; yêu cầu mời chỉ từ thành viên đã kết nối, LEFT chỉ được áp dụng cho chính người gửi. Nếu thiếu danh bạ hoặc UUID mâu thuẫn thì bỏ tín hiệu. Tag cũ chưa có call nonce/chữ ký nên không thay ACL server. F05 đã được sửa: chỉ xử lý conference_deleted khớp ID hội nghị hiện tại.

## 9 Tin nhắn phòng trực tiếp và phòng nhóm

> **Phần lịch sử:** Màn `MessagesView.vue`, `MessageList.vue`, `MessageComposer.vue`, `ChatService` và `eventBus.js` đã được gỡ khỏi bản Web SSO-only hiện hành (đường dẫn `/messages` tự chuyển về `/calls`). Tính năng lập danh sách và gọi nhóm hiện dùng `CallGroupsView.vue` cùng `callGroupsService.js` (xem chương 8).

## 10 Lịch sử cuộc gọi và bản ghi âm

`CallHistoryPanel.vue` được nạp khi mở tab **Lịch sử** trong Gọi điện & Danh bạ. Icon xanh lá chỉ gọi đi, xám đậm chỉ gọi đến và icon điện thoại đỏ chỉ cuộc gọi nhỡ. Danh sách và tab lọc dùng chung các icon này. Khi khung hẹp, thông tin cuộc gọi xuống dòng dưới liên hệ. Bộ lọc và thanh tìm kiếm nằm phía trên, phần danh sách tự cuộn trong chiều cao hiện tại của khung.

Tất cả gồm mọi bản ghi trong kết quả tìm kiếm. Gọi đến gồm cuộc đến đã nghe. Gọi đi gồm mọi cuộc đi, kể cả bị từ chối. Gọi nhỡ gồm cuộc đến chưa nghe. `getCallHistoryCategory()` trong `utils/callHistoryMapper.js` dùng chung cho bộ lọc service và giao diện.

### Xem lịch sử trong phạm vi 7 ngày

`CallHistoryPanel.fetchHistory` lấy snapshot RAM qua `historyService.getLocalHistory()` để hiển thị nhanh nếu có, sau đó gọi `historyService.getHistory({ forceRefresh })`. Giới hạn mặc định là 50 bản ghi gần nhất, kể cả sau khi ghép cuộc gọi tạm trong RAM. Màn hình tải lại khi được mở trong `KeepAlive`, hủy xác minh hồ sơ khi rời tab và kiểm tra thế hệ request trước khi cập nhật giao diện.

Service gọi `GET /api/call-logd/1.0/users/me/cdr?limit=...&order=start&direction=desc&from=...` với `from` là 00:00 của ngày cách hôm nay 6 ngày theo giờ trình duyệt. Service dùng cùng phạm vi để lọc CDR từ máy chủ và RAM. Màn Lịch sử cập nhật lại danh sách khi qua nửa đêm. Ô tìm kiếm và các tab Tất cả, Gọi đến, Gọi đi, Gọi nhỡ dùng tập dữ liệu 7 ngày này.

`mapCallHistoryRecord` nhận từng CDR và máy lẻ hiện tại để xác định chiều. Với cuộc gọi `internal`, nguồn trùng máy lẻ của mình được coi là `outbound`; nếu không là `inbound`.

```json
{
  "items": [{
    "id": "cdr-42",
    "call_direction": "internal",
    "source_extension": "1000",
    "destination_extension": "4321",
    "destination_name": "An",
    "answered": true,
    "duration": 48,
    "start": "2026-11-19T10:00:00Z"
  }]
}
```

UI nhận model có `date`, `name`, `extension`, `peerUuid`, `isInternalPeer`, `dept`, `direction`, `status`, `answered`. Khi mở tab hoặc bấm Làm mới, `CallHistoryPanel.verifyHistoryContacts()` nhờ `contactService.readPublishedMembers()` xác minh một lô UUID đang hiển thị qua `/api/directory/members`. Kết quả thành công ghi vào `historyProfiles` của riêng màn hình. Nếu UUID vắng mặt hoặc máy lẻ đã đổi, hàng nội bộ chỉ hiện máy lẻ trên CDR. Nếu truy vấn hồ sơ lỗi, view giữ thông tin đang có. Số ngoài vẫn có thể dùng tên trên CDR.

Khi Call-Logd trả lỗi HTTP/mạng/timeout/hết phiên, `_fetchAndMergeHistory()` phân giải khóa thông báo qua `resolveHistoryLoadMessage()` + `localizedError()`, lưu vào `state.loadFailure` (để `historyService.loadError` dịch động qua `translateError()`) và ném lỗi để `CallHistoryPanel` hiển thị khung lỗi (`role="alert"`) kèm nút thử lại (hoặc banner lỗi nếu đang có cache), tránh báo nhầm "Không có bản ghi". Khi bấm Gọi lại bị chặn (đang có cuộc gọi, thiếu máy lẻ hoặc gọi chính mình), `handleCallback()` phát sự kiện `app-toast` thay vì `alert()`.

`HistoryService.addRecord` còn ghi CDR tạm trong RAM ngay sau kết thúc cuộc gọi, trước khi server kịp phản ánh vào call-logd. Service ghép bản tạm và dữ liệu server để hạn chế trùng; cache RAM này không phải dữ liệu bền vững.

### Lưu ý về ghi âm

`RecordingService` và `useRecordingPlayer.js` đã được gỡ khỏi bản Web hiện hành. `CallHistoryPanel` chỉ hiển thị nhật ký cuộc gọi và thao tác gọi lại/sao chép số máy lẻ.

## 11 Cài đặt hệ thống

`AppHeader` phát `open-settings`; `App.vue` mở `SettingsModal`. Bản hiện hành chỉ giữ phần cấu hình thiết bị âm thanh cục bộ (`Microphone` và `Loa / Tai nghe`); `SettingsService`, cấu hình DND/chuyển tiếp, trạng thái `dnd` trên Header, biểu mẫu đổi/đặt lại mật khẩu, thanh trượt `ringtoneVol` và cờ phân hệ `config/features.js` đã được gỡ bỏ.

### Microphone và loa

Trình duyệt dùng `mediaDevices` để liệt kê thiết bị và xin microphone khi kiểm tra. `useMicrophoneMeter` sở hữu stream, `AudioContext`, `analyser` và vòng `requestAnimationFrame` để hiển thị mức tín hiệu; đóng modal phải dừng track/context.

`SettingsModal` chuyển ID loa đang chọn cho `PhoneAdapter.testSpeaker()`. Adapter áp dụng `setSinkId()` trên thẻ audio trước khi phát âm thử. Khi lưu, adapter xác minh loa ngay cả khi chưa gọi, rồi đồng bộ đầu ra SDK và thẻ phát dự phòng. `CallService` kiểm tra loa đã lưu khi khởi tạo SDK. Nếu đầu ra cũ không dùng được, kết nối dùng loa mặc định của hệ thống và Web báo lý do. Lựa chọn của người dùng vẫn được lưu tại trình duyệt cho lần sau.

Chọn mic để thử chỉ khởi động lại phép đo. Khi bấm Lưu, `PhoneAdapter.applyAudioDevices` áp dụng vào SDK và audio element khi trình duyệt hỗ trợ; sau đó mới lưu ID lựa chọn vào `localStorage` (`smartcall_selected_mic`, `smartcall_selected_speaker`). Chọn thiết bị ở UI không bảo đảm mọi trình duyệt hỗ trợ `setSinkId` giống nhau.

## 12 Theo một request HTTP từ đầu đến cuối

### Ví dụ thực tế là đọc danh bạ hoặc lưu nhóm gọi qua FastAPI

Khi người dùng tra danh bạ hoặc tạo/sửa một nhóm gọi ở `CallGroupsView`, request đi qua tầng API dùng chung tới backend FastAPI cùng origin (`/api/...`).

Đường đi cụ thể là `CallGroupsView` → `callGroupsService.saveCallGroup` → `requestSmartCall` (`services/common/smartCallApi.js`) → `createSessionFetch` → `fetch` của trình duyệt. Khi backend xác nhận lưu hoặc xóa, view cập nhật danh sách và gửi sự kiện `app-toast`. Cảnh báo không có người khả dụng và lỗi khi bắt đầu gọi nhóm cũng dùng `AppToast.vue` để tự ẩn sau 4 giây. Nếu vẫn có người gọi được, hộp xác nhận nêu lý do thành viên bị bỏ qua trước khi quay số. Lỗi trong form vẫn hiện cạnh thao tác để người dùng sửa hoặc thử lại.

Khi mở sửa nhóm, `CallGroupsView` đọc hồ sơ theo UUID, rồi nhờ `ContactService` nạp trạng thái cho cả các thành viên nằm ngoài kết quả tìm kiếm đang mở. Danh sách thành viên đã chọn dùng `ContactPresenceDot` để hiện kết nối bằng chấm xanh hoặc xám và nhận cập nhật qua WebSocket. Khi socket nối lại, view làm mới trạng thái của danh sách đang sửa.

```javascript
// Tương ứng cách callGroupsService gọi backend hiện tại
export function saveCallGroup(token, id, name, members) {
  return requestSmartCall(id ? 'call-groups/' + encodeURIComponent(id) : 'call-groups', token, {
    method: id ? 'PUT' : 'POST',
    body: { name, members },
  })
}
```

`requestSmartCall` gắn `X-Auth-Token`, `credentials: 'same-origin'`, `Content-Type: application/json`, timeout 25 giây và đọc JSON an toàn (kể cả khi proxy trả body rỗng hoặc HTML). Các luồng gọi thẳng Wazo (`CallControlApi`, `ContactService`, `HistoryService`, `AuthService`) dùng `createSessionFetch` kèm `X-Auth-Token` và `https://{host}/api/...`.

Với HTTP `204` thành công không có JSON body (ví dụ ghi Yêu thích Dird hay xóa nhánh Calld), caller chỉ kiểm tra `response.ok` hoặc status trước khi xác nhận state.

### Nhìn request trong DevTools

Mở Network và lọc theo phần đường dẫn, ví dụ `/api/directory/contacts`, `/api/call-groups` hoặc `/api/call-logd/1.0/users/me/cdr`. Đối chiếu Request Method, URL, Status Code, Request Headers, Payload và Response. Khi chia sẻ ảnh/log, che `X-Auth-Token`, `X-CSRF-Token`, `Authorization`, cookie và các dữ liệu riêng tư.

Nếu không thấy HTTP request khi bấm gọi, có thể thao tác đang qua SDK/SIP/WebSocket hoặc bị `CallService`/`callPolicy` chặn trước bước gửi. Đặt breakpoint trong `handleDial` và `startCall` để biết nó dừng ở đâu; không mặc định lỗi là do API server.

### Những kiểu lỗi khác nhau

| Hiện tượng | Ý nghĩa thường gặp trong luồng này |
| --- | --- |
| Không phát request | UI chưa gọi hàm, điều kiện chặn, thiếu token hoặc lỗi JS |
| Request bị chặn trước response | CORS, chứng chỉ, mạng, DNS hoặc secure context |
| HTTP401 | Credential thiếu/hết hiệu lực hoặc server từ chối xác thực |
| HTTP403 | Server không cấp quyền cho thao tác (hoặc thiếu CSRF/Origin với cookie backend) |
| HTTP404 | Đường dẫn/nguồn/đối tượng không tồn tại; có nhánh fallback riêng |
| HTTP500 hoặc 503 | Server/dịch vụ phía sau lỗi hoặc chưa sẵn sàng |
| HTTP thành công nhưng UI sai | Mapping, state, reactivity, chọn sai ID hoặc response đã lỗi thời |

`fetch` chỉ reject với các lỗi kiểu mạng/abort, không tự reject mọi HTTP 4xx/5xx. Caller phải kiểm tra `res.ok` hoặc status. `await` giúp viết chuỗi bất đồng bộ dễ đọc; nó không đóng băng toàn bộ giao diện để chờ mạng.

### Ba lớp bảo vệ không được nhầm

HTTP kiểm tra server có nhận lệnh thành công không. `sessionScope` kiểm tra kết quả còn thuộc đúng phiên Web không. Mapper kiểm tra/đổi dữ liệu sang dạng UI cần. Không lớp nào tự thay thế ACL của server.

Ví dụ API trả 200 cho request của A nhưng B đã đăng nhập trước lúc body được đọc: response không nên được đưa lên UI của B. Ngược lại, scope còn đúng mà server trả 403 thì không được báo thành công.

### Cách chia lớp request hiện tại

Các endpoint SmartCall trên FastAPI đi qua `smartCallApi.js` (token Wazo), `singleIdApi.js` (`/api/auth/*` với cookie phiên và `X-CSRF-Token`) hoặc `adminApi.js` (`/api/admin/*`). Các lời gọi trực tiếp Wazo (`CallControlApi`, `ContactService`, `HistoryService`, `AuthService`) dùng `createSessionFetch` từ `sessionScope.js`. `WazoApiClient` (`apiClient.js`), `SettingsService`, `ChatService` và `RecordingService` đã được gỡ bỏ.

Không được lấy một catch im lặng hoặc mảng rỗng làm bằng chứng server đang không có dữ liệu (ví dụ `HistoryService` và `CallHistoryPanel` truyền lỗi qua `state.loadFailure` / getter `loadError` để hiển thị giao diện lỗi rõ ràng).

## 13 WebSocket sự kiện và cập nhật giao diện

`EventConnection` (`services/realtime/wazoEvents.js`) mở `wss://{host}/api/websocketd/?token=...&version=2`. Khi socket mở, nó gửi các lệnh `subscribe` theo `event_name` (`call_created`, `call_answered`, `call_updated`, `call_ended`, các sự kiện `adhoc_conference_*`/`conference_user_participant_*`, `chatd_presence_updated`, `chatd_user_presence_updated`) rồi `op: start`. Đường truyền này giữ kết nối để server chủ động báo thay đổi.

Envelope mà `handleWazoEvent` (`services/realtime/wazoEventHandler.js`) đang xử lý có dạng:

```json
{
  "op": "event",
  "data": {
    "name": "chatd_user_presence_updated",
    "data": {
      "uuid": "u-peer",
      "state": "available",
      "status": "available"
    }
  }
}
```

`EventConnection` chịu trách nhiệm socket và reconnect, rồi gọi thẳng callback `onEnvelope` → `handleWazoEvent(eventContext, envelope)`. `wazoEventHandler.js` đọc tên/nội dung để cập nhật trực tiếp `ContactService`, `GroupCallService`, `CallService` hoặc `AuthService` (`EventHub` / `services/realtime/eventBus.js` đã được gỡ bỏ).

Ngoài `onEnvelope`, các module giao tiếp chéo bằng `window` `CustomEvent` / `Event` và `SDK Phone` events:

| Sự kiện | Nơi phát hoặc chuyển tiếp | Nơi nhận tiêu biểu |
| --- | --- | --- |
| `app-login-success` | `CallbackView.vue` | `App.vue` |
| `app-toast` | Các màn và thành phần giao diện như `AppHeader`, `CallHistoryPanel`, `CallsView` và `CallGroupsView` | `AppToast.vue` trong `App.vue` |
| `smartcall-cdr-updated` | `HistoryService` | `CallHistoryPanel.vue` |
| `smartcall-call-ended` | `CallService` | `CallsView.vue` |
| `smartcall-directory-reconnect` | `createServices.js` (hook `onConnected`) | `DirectoryPanel.vue` |
| `smartcall-session-kicked` | `AuthService` | `App.vue` |
| `ON_CALL_ACCEPTED` | SDK Phone | `phoneEvents.js` |

Có ba điều cần kiểm tra khi debug event: event có tới không, tên/schema có đúng không, event có thực sự thuộc phiên/cuộc gọi đang hoạt động không. Chỉ kiểm tra `event.name` là chưa đủ cho quyền và danh tính đối tượng.

Nếu một trang được `KeepAlive` giữ lại, nó có thể vẫn còn listener. Tác vụ chỉ nên cập nhật/phát media khi view còn hoạt động; tài nguyên cần có đường dừng trên `onDeactivated`/`onUnmounted` phù hợp.

## 14 Phía Android có file API còn Web thì sao

### File Android thực tế chứa gì

File `FileQuest/CodeAndroid/wazoApiService.py` có dòng đầu `WazoApiService.java` và nội dung Java interface dùng Retrofit. Phần mở rộng `.py` là tên file lưu tham khảo, không biến đoạn code đó thành Python.

Ví dụ interface khai báo `@GET` cho danh bạ/CDR, `@POST` cho phòng/conference/token, `@PUT` cho presence và `@DELETE` cho phiên/nhánh gọi. `@Header`, `@Path`, `@Query`, `@Body` mô tả cách tạo request. Retrofit thực hiện phần HTTP; DTO biểu diễn dữ liệu trả về.

Nó tập trung các lời gọi REST được khai báo trong file đó. Không đồng nghĩa mọi SIP/WebRTC/socket và mọi API nội bộ thư viện Android đều nằm ở đó. Logic Activity, lifecycle, quyền mic và điều khiển cuộc gọi vẫn có nơi khác.

### Bản Web đang có phần tương đương nào

| Phần Web hiện có | Tương đương trách nhiệm gì | Phạm vi thực tế |
| --- | --- | --- |
| `smartCallApi.js`, `singleIdApi.js`, `adminApi.js`, `releaseService.js` | Cổng HTTP tới backend FastAPI | Dùng chung cho `/api/directory/*`, `/api/call-groups*`, `/api/auth/*`, `/api/admin/*` (gồm `/api/admin/releases*`) và `/api/v1/check-update` |
| `CallControlApi` | Một API service theo nhóm endpoint | REST Calld cho active call và hội nghị |
| `createSessionFetch` | Fetch được ràng buộc phiên | Kiểm tra context và đọc body |
| `AuthService`, `ContactService`, `HistoryService` | Vừa transport Wazo vừa nghiệp vụ | Gọi thẳng một số endpoint Wazo qua `createSessionFetch` |
| `sdk.Auth` và `sdk.Phone` | Thư viện kết nối mức cao | Có lời gọi/protocol nội bộ không khai báo thành URL trong source Web |

Vì vậy câu trả lời là: Web đã gom phần API qua FastAPI vào các helper dùng chung (`smartCallApi`, `singleIdApi`, `adminApi`) và gom điều khiển cuộc gọi vào `CallControlApi`, nhưng các lời gọi trực tiếp sang Wazo vẫn còn phân tán một phần ở `AuthService`/`ContactService`/`HistoryService`.

### Có nên tập trung API không

Nên giữ tách bạch transport với nghiệp vụ để người mới dễ tìm "endpoint này ở đâu" và xử lý timeout/lỗi đồng nhất. Việc dùng SDK cho SIP và các module helper nhỏ cho HTTP là bình thường.

Tuy nhiên một file API không nên chứa cả tạo UI, sorting, đồng hồ gọi, lifecycle, permission popup và cache. Nếu chuyển toàn bộ service vào `API.js` thì chỉ đổi tên một file lớn, không giải quyết sự khó hiểu.

### Hướng đơn giản phù hợp dự án này

Mô hình thực tế đã áp dụng cho API backend là tách helper transport (`smartCallApi.js`) khỏi service/view gọi nghiệp vụ:

```text
View
  -> Feature service hoặc composable
  -> smartCallApi / CallControlApi / Wazo REST
  -> createSessionFetch
  -> Backend FastAPI hoặc Wazo
```

Luồng SDK Phone và WebSocket vẫn có adapter riêng (`wazoPhone.js`, `wazoEvents.js`). Không bắt chúng đi qua một hàm fetch JSON chỉ để trông giống Android.

Ví dụ cách gọi hiện tại trong `callGroupsService.js`:

```javascript
export async function listCallGroups(token) {
  return (await requestSmartCall('call-groups', token)).items
}
```

API helper trả DTO/kết quả request; service/view quyết định cập nhật state nào, giữ lựa chọn nào, có được thực hiện lệnh không. Mapper chuẩn hóa trường dữ liệu.

### Điều kiện để việc gom API có ích

1. Mỗi hàm có method/path/body/query và kiểu kết quả rõ; có JSDoc/typedef nếu vẫn dùng JavaScript.
2. Thống nhất xử lý HTTP 204, abort, 401/403, lỗi server và lỗi parse JSON.
3. Không giấu thất bại dưới mảng rỗng trừ khi hợp đồng nói rõ là trả cache/dự phòng.
4. Token/host lấy từ cùng một nguồn, không tự hardcode riêng ở mỗi nhóm.
5. Test request contract và giữ các test nghiệp vụ/race hiện có.
6. Chuyển từng nhóm, không copy endpoint Android mà Web chưa dùng; không đổi endpoint theo phỏng đoán.
7. Không đổi quyền server thành kiểm tra trên UI. Lớp API gọn hơn không tự sửa được lỗ hổng phân quyền.

## 15 Đọc và sửa dự án như người mới

### Bài thực hành một là lần nút Gọi

Mở `CallsView`, tìm `handleDial`. Đi tới `CallService.startCall`, đọc điều kiện chặn và `callPolicy`. Tiếp tục `placeSdkCall` rồi `createCallAcceptedHandler`. Cuối cùng quay lại `CallsView` tìm computed từ `callState.activeCall`. Bạn phải chỉ ra được nơi tạo ID Web, nơi nhận SDK session và nơi chuyển `connected`.

### Bài thực hành hai là thêm một trường danh bạ để hiển thị

Trước tiên kiểm tra backend `/api/directory/*` hoặc Wazo có trả trường đó không. Nếu có, thêm mapping ở `contactMapper` để tạo tên UI ổn định. Sau đó bổ sung chỗ hiển thị trong `ContactCard`/`DirectoryPanel` và test mapper với dạng `items`/bảng cột phù hợp. Không đọc field server rải rác ở mọi template.

Nếu server chưa có trường, sửa giao diện không tự tạo ra dữ liệu thật; cần hợp đồng API trước.

### Bài thực hành ba là theo dấu lỗi tải Lịch sử cuộc gọi

Mở `CallHistoryPanel.vue`, lần từ `onMounted`/`onActivated` → `fetchHistory` → `historyService.getHistory({ forceRefresh })` → `_fetchAndMergeHistory`. Kiểm tra tham số `from` sinh từ `getRecentHistoryRange()`, nhánh lỗi gán `state.loadFailure` qua `resolveHistoryLoadMessage()` để `loadError` dịch động, guard `request === historyRequest` trong `finally`, và giao diện `role="alert"` + nút thử lại trong `CallHistoryPanel.vue`. Xem ca kiểm thử tương ứng ở `tests/unit/history-enrichment.test.js`.

### Khi sửa lỗi hãy trả lời sáu câu hỏi

- Người dùng làm thao tác nào và mong điều gì?
- Hàm UI đầu tiên nhận thao tác là gì?
- Service/composable nào sở hữu quyết định?
- Có HTTP, SDK, WebSocket hoặc thiết bị nào tham gia?
- Response/event thuộc đúng session/call/selection hiện tại không?
- State đổi ở đâu và test có quan sát đúng state/giao diện không?

### Những việc không nên làm

Không sửa `node_modules` hoặc `dist` để vá tính năng. Không thêm `fetch` vào template/view vì thấy tiện. Không bỏ `assertSessionContext` để làm lỗi biến mất. Không lấy display name làm UUID hay username. Không tự coi timer hoặc toast là xác nhận server đã thực hiện lệnh.

Không bật lại ghim/read receipt vì nhìn thấy comment lịch sử. Không tạo endpoint backend/IdP chưa tồn tại. Không copy nguyên lifecycle Android sang Vue; trên Web cần lifecycle component, tab, quyền trình duyệt và SDK khác nhau.

## 16 Những giới hạn người mới cần biết

- Backend FastAPI trong `backend/` xử lý Single ID, danh bạ (`/api/directory/*`), nhóm gọi (`/api/call-groups*`) và quản trị (`/api/admin/*`), còn thoại/CDR/presence vẫn gọi Wazo trực tiếp từ trình duyệt. Không đặt secret IdP/admin vào biến `VITE_*`.
- `Gate` xác thực (`SdkAuthenticationGate`) giữ khóa SDK đến khi request cũ và logout hoàn tất. Nếu SDK treo hoặc cleanup lỗi, cần chờ/tải lại trang. Không bắt đầu login chồng để che lỗi.
- `GROUP`/`GROUP_SYNC`/`ADD_REQ`/`LEFT`/`NOTICE` kiểm tra UUID, peer, host và thành viên; kiểm tra Web không thay thế ACL Wazo. Schema Android cũ chưa có nonce/chữ ký ràng buộc mỗi cuộc gọi.
- Thiếu conference ID/`call_id` đáng tin thì bỏ qua event hội nghị; không đoán theo tên hoặc số người.
- Bộ kiểm thử hiện có **264 test** trên **30 file** Vitest (cùng **165 test** backend) kiểm soát SDK/network/device/DB tại ranh giới; chưa thay thế kiểm tra SIP, media, IdP, PostgreSQL và Android trên môi trường công ty thật. Không khẳng định coverage 100% hoặc không còn mọi lỗi.
- `SettingsModal` hiện chỉ cấu hình microphone và loa cục bộ; các luồng cũ (`MessagesView`/`ChatService`, `LoginView`, `RecordingService`, `SettingsService`, `idp-logout`) đã được gỡ bỏ. Ghim/read receipts/trạng thái đã gửi-đã xem vẫn bị bỏ.

## 17 Danh mục từng file source và lý do đặt tại đó

Đây là danh mục toàn bộ **60 module Web** (`.js`/`.vue`) hiện hành trong `frontend/src` (cùng 3 file từ điển `locales/{vi,en,ko}.json`). Các nhóm là thư mục vật lý hiện tại, không phải các tầng kiến trúc bắt buộc. File cấu hình/test được giải thích ở chương 18.

| File | Trách nhiệm cụ thể | Khi nào mở file này |
| --- | --- | --- |
| [App.vue](../frontend/src/App.vue) | Khung ứng dụng, tách `isStandalonePage` (`/callback`, `/download`, `/admin`), điều hướng chọn site/SSO, modal và toast | Sửa logout, menu, vòng đời phiên hoặc modal gọi đến |
| [components/call/ActiveCallPanel.vue](../frontend/src/components/call/ActiveCallPanel.vue) | Tên/avatar, thời gian và nút đàm thoại (dùng chung `@keyframes` từ `CallsView.vue`) | Sửa phần hiển thị cuộc gọi đang diễn ra |
| [components/call/AddParticipantModal.vue](../frontend/src/components/call/AddParticipantModal.vue) | Tìm/lọc người có thể mời theo `loadContacts`, giữ lựa chọn và kiểm tra khả dụng trước khi xác nhận | Sửa hộp thoại mời người vào cuộc gọi |
| [components/call/DialerPanel.vue](../frontend/src/components/call/DialerPanel.vue) | Ô số và bàn phím; phát `digit`/`dial`/`erase` | Sửa phím số và bố cục bàn phím |
| [components/call/IncomingCallModal.vue](../frontend/src/components/call/IncomingCallModal.vue) | Thông báo cuộc gọi đến, dọn timer/chuông; phát `accept`/`reject`/`timeout` | Sửa UI nhận cuộc gọi |
| [components/common/AdminAccountsPanel.vue](../frontend/src/components/common/AdminAccountsPanel.vue) | Form thêm tài khoản Admin/Super Admin và danh sách quyền hiện có trong tab Quản lý Admin | Sửa giao diện phân quyền `super_admin` |
| [components/common/AdminReleasesPanel.vue](../frontend/src/components/common/AdminReleasesPanel.vue) | Giao diện 2 cột upload `.apk` (tiến độ `%`), preview JSON `/api/v1/check-update` và bảng lịch sử 5 cột với xác nhận xóa inline | Sửa tab Phiên bản App trong `/admin` |
| [components/common/AppToast.vue](../frontend/src/components/common/AppToast.vue) | Nhận sự kiện `app-toast` và hiển thị thông báo nổi tự ẩn | Đổi vị trí, kiểu hoặc thời gian hiển thị toast |
| [components/common/LanguageSelector.vue](../frontend/src/components/common/LanguageSelector.vue) | Bộ chọn ngôn ngữ Việt/Anh/Hàn dùng chung trên Header và các trang độc lập | Sửa menu chuyển ngôn ngữ giao diện |
| [components/common/SettingsModal.vue](../frontend/src/components/common/SettingsModal.vue) | Chọn microphone/loa cục bộ, VU meter và thử loa | Sửa phần thiết bị âm thanh trong cài đặt |
| [components/common/SiteSelectorShell.vue](../frontend/src/components/common/SiteSelectorShell.vue) | Màn hình chọn khu vực (`V1`/`V3`), kiểm tra TLS tổng đài và mở Single ID | Sửa giao diện chọn site trước đăng nhập |
| [components/common/UiIcon.vue](../frontend/src/components/common/UiIcon.vue) | Định nghĩa 32 icon SVG và 23 `iconGlyphs` dùng chung (đã gỡ `'status-busy'`) | Thêm hoặc sửa icon trong ứng dụng |
| [components/common/UserAvatar.vue](../frontend/src/components/common/UserAvatar.vue) | Hiển thị avatar theo ảnh tổ chức/chữ cái viết tắt và hộp thoại xem ảnh lớn | Sửa hiển thị hoặc preview avatar |
| [components/contacts/ContactCard.vue](../frontend/src/components/contacts/ContactCard.vue) | Một liên hệ, chấm trạng thái, sao yêu thích và nút gọi/chỉ đọc (`readonlyMode`) | Sửa giao diện một hàng liên hệ |
| [components/contacts/ContactPresenceDot.vue](../frontend/src/components/contacts/ContactPresenceDot.vue) | Chấm trạng thái xanh/xám (xanh cho `online`/`busy`/`ringing`/`away`, đã bỏ `dnd`) | Sửa quy tắc hiển thị chấm trạng thái |
| [components/contacts/DirectoryPanel.vue](../frontend/src/components/contacts/DirectoryPanel.vue) | Các tab danh bạ (Tất cả, Yêu thích, Bộ phận, Gọi nhóm), tìm kiếm, lọc (chỉ giữ `online`/`offline`) và danh sách kết quả | Sửa giao diện hoặc luồng thao tác danh bạ |
| [components/layout/AppHeader.vue](../frontend/src/components/layout/AppHeader.vue) | Tên người dùng, badge site, trạng thái SIP, đổi presence (`available`/`away`, đã bỏ `dnd`) và nút cài đặt/logout | Sửa Header hoặc điều khiển presence |
| [components/layout/AppSidebar.vue](../frontend/src/components/layout/AppSidebar.vue) | Thanh điều hướng Gọi điện & Danh bạ và Lịch sử cuộc gọi | Sửa menu điều hướng bên trái |
| [composables/useCertificateTrust.js](../frontend/src/composables/useCertificateTrust.js) | Kiểm tra chứng chỉ HTTPS/TLS tổng đài, mở popup tin cậy và theo dõi kết nối lại | Sửa quy trình tin cậy chứng chỉ đa site |
| [composables/useDirectoryResults.js](../frontend/src/composables/useDirectoryResults.js) | Debounce tìm kiếm, hủy request cũ, giữ trạng thái tải/lỗi cho `DirectoryPanel` và modal mời | Sửa cơ chế tải/lọc danh bạ phản hồi theo phiên |
| [composables/useMicrophoneMeter.js](../frontend/src/composables/useMicrophoneMeter.js) | Preview mic/VU meter và thu hồi stream đến muộn | Sửa mic preview/lifecycle |
| [i18n/brand.js](../frontend/src/i18n/brand.js) | Nguồn chân lý duy nhất `APP_BRAND_NAME` / `APP_BRAND` cho tên hiển thị thương hiệu trên Web, HTML `<title>`, router và i18n | Đổi tên hiển thị sản phẩm đồng loạt ở một chỗ |
| [i18n/index.js](../frontend/src/i18n/index.js) | Khởi tạo Vue I18n (`vi`/`en`/`ko`), tự gắn tham số `APP_BRAND`, `t()`, `localizedError()`, `translateError()` và `languageTag` | Sửa quy tắc dịch thông báo/lỗi backend |
| [main.js](../frontend/src/main.js) | Điểm khởi tạo Vue, gắn i18n, error handler toàn cục và gắn router | Tìm nơi ứng dụng bắt đầu |
| [router/index.js](../frontend/src/router/index.js) | Ánh xạ các trang, chuyển liên kết Gọi nhóm/Lịch sử cũ vào các tab tương ứng | Thêm trang hoặc sửa điều hướng |
| [services/audio/audioService.js](../frontend/src/services/audio/audioService.js) | `CallToneService` phát tiếng phím, chuông chờ và nhạc báo cục bộ | Sửa âm báo Web |
| [services/audio/wazoPhone.js](../frontend/src/services/audio/wazoPhone.js) | `PhoneAdapter` giữ thiết bị, remote stream và phần can thiệp auto-hold SDK | Sửa mic/loa/audio hoặc tương thích SDK |
| [services/auth/adminApi.js](../frontend/src/services/auth/adminApi.js) | Gọi cụm `/api/admin/*` (Single ID quản trị, duyệt SSO, chuyển site, danh bạ và `/api/admin/releases*` upload XHR/xóa APK) | Sửa API trang `/admin` |
| [services/auth/authService.js](../frontend/src/services/auth/authService.js) | Single ID SSO, restore/refresh/logout, `smartcall_client_id` dùng chung tab và thu hồi phiên | Sửa xác thực/định danh/cleanup phiên |
| [services/auth/sdkAuthenticationGate.js](../frontend/src/services/auth/sdkAuthenticationGate.js) | Tuần tự hóa thao tác Auth SDK có side effect | Sửa timeout và SDK session về muộn |
| [services/auth/sessionScope.js](../frontend/src/services/auth/sessionScope.js) | Đánh dấu chủ sở hữu phiên, abort fetch và chặn kết quả cũ | Sửa ranh giới tài khoản/request |
| [services/auth/singleIdApi.js](../frontend/src/services/auth/singleIdApi.js) | Helper gọi cụm `/api/auth/*` với cookie phiên và `X-CSRF-Token` | Sửa giao tiếp API Single ID |
| [services/calls/callApi.js](../frontend/src/services/calls/callApi.js) | `CallControlApi` chứa HTTP điều khiển Calld | Thêm/sửa endpoint gọi/hội nghị |
| [services/calls/callService.js](../frontend/src/services/calls/callService.js) | `CallService` gọi, nhận, cúp, tắt microphone, kết nối SIP và quản lý trạng thái cuộc gọi | Sửa luồng một nhánh và kiểm tra SIP ID |
| [services/calls/groupCallService.js](../frontend/src/services/calls/groupCallService.js) | `GroupCallService`: mời nhánh, timeout, ghép và dọn hội nghị | Sửa nghiệp vụ gọi nhóm |
| [services/calls/phoneEvents.js](../frontend/src/services/calls/phoneEvents.js) | Callback SDK đã đặt tên (`ON_CALL_*`, `rejectBusyIncomingCall`), gắn đúng listener/session/call | Tìm xử lý sự kiện thoại SDK |
| [services/common/loggerService.js](../frontend/src/services/common/loggerService.js) | `LoggerService` che thông tin nhạy cảm và in log ra Console | Sửa định dạng/che dữ liệu log |
| [services/common/smartCallApi.js](../frontend/src/services/common/smartCallApi.js) | `requestSmartCall` gọi backend `/api/*` kèm `X-Auth-Token` và timeout | Sửa chuẩn lỗi/JSON với FastAPI |
| [services/createServices.js](../frontend/src/services/createServices.js) | Tạo service và nối dependency/lifecycle/hook socket tại một nơi | Thêm dependency hoặc tạo fixture kiểm thử |
| [services/data/callGroupsService.js](../frontend/src/services/data/callGroupsService.js) | CRUD nhóm gọi cá nhân qua `/api/call-groups` | Sửa lưu/tải/xóa nhóm gọi |
| [services/data/contactService.js](../frontend/src/services/data/contactService.js) | Danh bạ backend `/api/directory/*`, Dird, Chatd presence (đã bỏ `dnd`), yêu thích và hydrate UUID | Sửa nguồn danh bạ, presence hoặc favorite |
| [services/data/historyService.js](../frontend/src/services/data/historyService.js) | Call-logd CDR (phạm vi 7 ngày `from`), ánh xạ CDR, thông báo lỗi và cache RAM tạm | Sửa lịch sử cuộc gọi |
| [services/data/releaseService.js](../frontend/src/services/data/releaseService.js) | Gọi endpoint công khai `GET /api/v1/check-update`, chuẩn hóa 10 trường JSON và định dạng kích thước APK | Sửa kiểm tra phiên bản APK mới nhất |
| [services/index.js](../frontend/src/services/index.js) | Lắp SDK thật vào bộ service và export instance | View lấy service từ đây; nghiệp vụ không import ngược file này |
| [services/realtime/wazoEventHandler.js](../frontend/src/services/realtime/wazoEventHandler.js) | Phân loại envelope WebSocket; xử lý presence, tín hiệu nhóm và ID hội nghị | Tìm `GROUP`/`ADD_REQ`/`LEFT`/`NOTICE`/`conference_deleted` |
| [services/realtime/wazoEvents.js](../frontend/src/services/realtime/wazoEvents.js) | `EventConnection` sở hữu một socket và reconnect theo thế hệ | Sửa subscribe/kết nối/đóng WebSocket |
| [state/avatarState.js](../frontend/src/state/avatarState.js) | Theo dõi các URL avatar tải lỗi để tránh yêu cầu lặp | Sửa cache lỗi avatar |
| [state/callState.js](../frontend/src/state/callState.js) | `callState` (`isRegistered`, `dialing`, `activeCall`, `incomingCall`) và `createGroupCallState()` | Đọc các trường trạng thái cuộc gọi/hội nghị |
| [state/sessionState.js](../frontend/src/state/sessionState.js) | `userSessionState` cho hồ sơ người đang đăng nhập | Đọc tên/UUID/máy lẻ/email trên Header và View |
| [utils/avatar.js](../frontend/src/utils/avatar.js) | Trích Knox ID, tạo URL avatar, chữ viết tắt và màu avatar ổn định | Sửa avatar dùng chung |
| [utils/callHistoryMapper.js](../frontend/src/utils/callHistoryMapper.js) | CDR → bản ghi lịch sử theo góc nhìn người dùng (`peerUuid`) | Sửa chiều gọi/trạng thái missed/định dạng CDR |
| [utils/callPolicy.js](../frontend/src/utils/callPolicy.js) | Chuẩn hóa máy lẻ và kiểm tra chặn cuộc gọi (`busy`/`ringing`/`offline`) | Sửa điều kiện cho phép gọi |
| [utils/contactMapper.js](../frontend/src/utils/contactMapper.js) | Dird/backend items hoặc bảng cột → Contact chuẩn, kiểm tra UUID Wazo | Sửa schema danh bạ |
| [utils/directorySearch.js](../frontend/src/utils/directorySearch.js) | Kiểm tra độ dài tối thiểu khi tìm theo tên/máy lẻ/email/mã nhân viên | Sửa quy tắc gợi ý tìm kiếm |
| [utils/userProfile.js](../frontend/src/utils/userProfile.js) | SDK/Confd/Single ID → hồ sơ Web có email và định danh rõ | Sửa cách đọc profile |
| [views/AdminView.vue](../frontend/src/views/AdminView.vue) | Trang quản trị độc lập (`/admin`, không có nút Single ID trên màn `!adminUser`): duyệt SSO, chuyển site, danh bạ và quản lý phát hành APK (`AdminReleasesPanel.vue`) | Sửa giao diện quản trị |
| [views/CallbackView.vue](../frontend/src/views/CallbackView.vue) | Hoàn tất đăng nhập Single ID (`/callback`), nạp hồ sơ, xử lý chờ duyệt và tin cậy chứng chỉ | Sửa luồng callback SSO |
| [views/CallGroupsView.vue](../frontend/src/views/CallGroupsView.vue) | Quản lý danh sách nhóm gọi cá nhân và gọi nhóm nhiều thành viên | Sửa màn hình/tab Gọi nhóm |
| [views/CallsView.vue](../frontend/src/views/CallsView.vue) | Nối sự kiện của UI gọi điện/danh bạ với router và service; định nghĩa `@keyframes` `.calls-view` | Tìm lệnh từ bàn phím/danh bạ/khung cuộc gọi |
| [views/DownloadView.vue](../frontend/src/views/DownloadView.vue) | Trang công khai (`/download`) hiển thị bản APK mới nhất từ `releaseService.js`, nút tải xuống và hướng dẫn cài đặt | Sửa trang tải ứng dụng Android |
| [components/call/CallHistoryPanel.vue](../frontend/src/components/call/CallHistoryPanel.vue) | Tab Lịch sử 7 ngày gần nhất, trạng thái lỗi/thử lại, lọc và gọi lại | Tìm luồng xem/lọc/gọi lại CDR |

Một phần CSS của màn hình gọi có selector phụ thuộc grid/trạng thái của trang. Khi tách component, các selector đó giữ namespace `.calls-view`; các animation dùng chung trong `CallsView.vue` gồm `calls-view-pulse-ring-amber`, `calls-view-fadeInModal`, `calls-view-scaleUpModal` (được `ActiveCallPanel.vue` và `AddParticipantModal.vue` dùng chung). Không chuyển API hoặc SDK vào component chỉ để làm View ngắn hơn.

State cuộc gọi/hội nghị được đặt chung file vì cùng thuộc một vòng đời gọi, nhưng vẫn là các object có chủ sở hữu riêng. Riêng SDK session trong Map không được deep reactive. Hợp đồng props/event của các component chính ở màn gọi:

| Component | Nhận dữ liệu | Phát sự kiện | Không làm |
| --- | --- | --- | --- |
| `DialerPanel` | Số nhập, liên hệ khớp, thông báo preview, trạng thái gọi | `digit`/`dial`/`erase` | Không gọi SDK |
| `ActiveCallPanel` | `call`, `group`, `contacts`, `myExtension`, `myName`, `myEmail`, `durationText`, `canAddParticipant` | `mute`/`hangup`/`add-participant` | Không tạo request |
| `DirectoryPanel` | `active`, `busy`, `myExtension`, `searchQuery`, `recentContacts`, các hàm tải/làm mới/hydrate | `call`/`remember`/`favorite`/`clear-search`/`clear-recent` | Không tự giữ token hay gọi thẳng SDK |
| `ContactCard` | Một `contact`, `groupSelectionMode`/`readonlyMode`/`selected`/`isSelf`/`canInvite` | `select`/`call`/`favorite`/`remember` | Không đọc session/service |
| `AddParticipantModal` | `isOpen`, `contacts`, `call`/`group`, `myExtension`, `canInviteContact`, `loadContacts`, `refreshPresence`, `submitting` | `close`/`confirm` | Không tự mời hoặc chuyển quyền host |

## 18 Các file cấu hình tài nguyên và kiểm thử

### Cấu hình frontend

| File hoặc thư mục | Dùng để làm gì và khi nào sửa |
| --- | --- |
| `index.html` | Trang HTML gốc có `#app` và script vào `main.js`; chỉnh metadata HTML hoặc điểm nạp |
| `package.json` | Khai báo dependency, script và Node engines; thêm thư viện có chủ đích tại đây |
| `package-lock.json` | Chốt cây phiên bản cho `npm ci`; đi cùng thay đổi dependency, không tùy ý xóa |
| `vite.config.js` | Vue plugin, alias `@` và proxy `/api` tới FastAPI khi dev |
| `vitest.config.js` | Plugin/alias, `happy-dom`, đường dẫn test và chế độ mock; không chứa logic sản phẩm |
| `eslint.config.js` | Các quy tắc phát hiện identifier/import/template sai; không chứng minh nghiệp vụ đúng |
| `jsconfig.json` | Alias cho editor để Ctrl Click và gợi ý import; cần khớp cấu hình Vite |
| `.prettierrc.json` | Quy ước trình bày code; format không tự sửa rule nghiệp vụ |
| `.env.example` | Mẫu cấu hình công khai để tạo `.env`; được lưu Git |
| `.env` | Cấu hình local, được ignore; `VITE_*` vẫn là cấu hình phía trình duyệt |
| `public/app-icon.webp` | Icon dùng theo URL `/app-icon.webp`, không cần import từ `src` |
| `public/favicon.ico` và `favicon.png` | Tài nguyên icon thay thế/được giữ; `index.html` đang tham chiếu icon được cấu hình |
| `node_modules` | Dependency/cache cài tự động; không sửa để vá source |
| `dist` | Build output; static host phục vụ phần này sau khi build |

`public` phù hợp tài nguyên cần URL cố định. Các style ứng dụng hiện nằm trong `<style>`/`<style scoped>` của từng file Vue SFC (`src/assets/main.css` đã được gỡ bỏ; reset `body` cho bản preview nằm tại `frontend/tests/group-ui-preview/preview.css`).

### Script kiểm tra kiến trúc

`frontend/scripts/check-architecture.mjs` dùng parser đọc **60 module Web** (`.js`/`.vue`), kiểm tra đường import cục bộ, cycle, service không import ngược `index.js`/`createServices.js` hoặc giao diện, `state`/`utils` thuần không import ngược nghiệp vụ/giao diện, HTTP trực tiếp trong SFC, field `callState` hợp lệ (`isRegistered`, `dialing`, `activeCall`, `incomingCall`) và dấu vết tính năng đã bỏ. Nó không chạy SIP, không phân tích toàn bộ quyền server và không chứng minh tất cả fetch dưới mọi alias đều được phát hiện.

Nếu checker thất bại, sửa nguyên nhân hoặc cập nhật rule có lý do. Không chuyển module sang vị trí khác chỉ để né kiểm tra.

### Bộ kiểm thử hiện hành

Bộ test frontend hiện gồm **30 file Vitest** (**264 test**): 13 file trong `components/` và 17 file trong `unit/`, cùng các helper và bộ xem trước UI:

| Nhóm / File dưới `frontend/tests` | Nội dung chính |
| --- | --- |
| `helpers/` (`createFixture.js`, `mountComponent.js`, `sdkPhoneEmitter.js`) | Tạo service thật với SDK/network/device/timer fixture, mount Vue thật bằng `createApp` và giả lập emitter `@wazo/sdk` |
| `group-ui-preview/` (`build.mjs`, `preview.css`, `preview.js`, `fixtures.js`, `index.html`) | Đóng gói bản HTML tĩnh xem trước UI gọi nhóm, cài đặt và danh bạ |
| `unit/services.test.js`, `unit/feature-contracts.test.js`, `unit/connection-lifecycle.test.js`, `unit/simplified-regressions.test.js` | Ownership phiên, ACK favorites, kết nối/listener SDK, lifecycle socket, logger và sửa lỗi dọn mã |
| `unit/outgoing-calls.test.js`, `unit/session-group-cleanup.test.js`, `unit/group-presence-security.test.js`, `unit/latest-fixes.test.js` | Chặn số/status (kiểm chứng đã bỏ DND), khóa quay số, hội nghị, thu hồi/cleanup nhóm, âm phím và `IncomingCallModal` |
| `unit/authentication-security.test.js`, `unit/single-id.test.js`, `components/single-id-callback.test.js`, `components/session-revocation.test.js` | SSO callback, chứng chỉ TLS, cross-tab `client_id`, chờ `logout()`, gate SDK và thu hồi phiên |
| `unit/paged-directory.test.js`, `unit/department-description.test.js`, `unit/directory-access-recovery.test.js`, `unit/ux-caches.test.js`, `unit/avatar.test.js`, `unit/mappers.test.js` | Tìm kiếm/phân trang danh bạ, `description`, phục hồi quyền nguồn, cache UX, `UserAvatar` và mapper CDR/contact |
| `unit/history-enrichment.test.js`, `components/history-avatars.test.js` | Lịch sử 7 ngày (`from`), lỗi Call-Logd, guard spinner, `app-toast`, làm giàu `(!email \|\| !dept)` và avatar lịch sử |
| `components/calls-layout.test.js`, `components/dialer-contact-preview.test.js`, `components/directory-page-contract.test.js`, `components/paged-directory.test.js`, `components/presentation.test.js` | Layout màn gọi, preview số bấm, `DirectoryPanel`, `AddParticipantModal`, `DialerPanel`, `UiIcon` và `ContactCard` |
| `components/call-groups-draft.test.js`, `components/call-groups-flow.test.js`, `components/feature-views.test.js`, `components/admin-approval.test.js`, `components/admin-releases.test.js` | Nhóm gọi cá nhân, `AppHeader` xác nhận presence (chỉ `available`/`away`), `SettingsModal`, luồng quản trị `/admin` (không còn nút Single ID thủ công), `AdminReleasesPanel` (upload XHR/xóa inline) và trang công khai `/download` (`DownloadView`) |

Test là ví dụ thực thi về hợp đồng mong đợi. Một số mock nhẹ hơn SDK thật nên vẫn có khoảng trống. Các ghi chú audit lịch sử nằm trong `doc/lich-su/refactor/AUDIT_REPRO_CASES.md`.

## 19 Sổ tra các API mà source Web đang gọi

Các URL tới backend SmartCall đi qua cùng origin (`/api/auth/*`, `/api/directory/*`, `/api/call-groups*`, `/api/admin/*`). Các URL Wazo trực tiếp tính từ host `AuthService`, bỏ phần `https://{host}`, dùng `X-Auth-Token` (trừ nhánh refresh có xác thực riêng). Cột dữ liệu mô tả phần code hiện đọc, không phải đặc tả toàn bộ response.

### Single ID và Quản trị (`/api/auth/*`, `/api/admin/*`)

| Lệnh và đường dẫn | Nơi gọi | Dữ liệu quan trọng |
| --- | --- | --- |
| Điều hướng `GET /api/auth/login` | `AuthService.beginSingleIdLogin` | Mở luồng OIDC Single ID tại IdP |
| `GET /api/auth/user_info` | `AuthService.getSingleIdProfile`, `CallbackView` | `profile`, `csrf_token` |
| `POST /api/auth/wazo-session` | `AuthService.completeSingleIdLogin` | Gửi `X-CSRF-Token` và `client_id`; nhận `token`, `refresh_token`, `user_uuid`, `host`, `profile` |
| `POST /api/auth/logout` | `AuthService.endSingleIdSession` | Gửi `X-CSRF-Token`, thu hồi phiên backend (đã gỡ `idp-logout`) |
| `GET /api/admin/sso/login`, `GET /api/admin/me`, `POST /api/admin/logout` | `adminApi.js`, `AdminView.vue` | Chuyển hướng/kiểm tra/đăng xuất phiên Single ID quản trị bằng cookie + CSRF + `smartcall.admin_users` |
| `GET/POST /api/admin/accounts`, `DELETE /api/admin/accounts/{email}` | `adminApi.js`, `AdminAccountsPanel.vue` | Xem, thêm và xóa tài khoản Admin/Super Admin trong PostgreSQL (chỉ `super_admin`) |
| `GET /api/admin/approvals`, `POST /api/admin/approvals/approve\|reject` | `adminApi.js` | Danh sách chờ duyệt SSO và thao tác phê duyệt/từ chối |
| `GET /api/admin/directory/contacts`, `GET /api/admin/directory/departments` | `adminApi.js` | Tra cứu danh bạ và bộ phận trong trang `/admin` |
| `GET/POST /api/admin/releases`, `DELETE /api/admin/releases/{id}` | `adminApi.js`, `AdminView.vue`, `AdminReleasesPanel.vue` | Xem lịch sử/endpoint check-update, stream upload `.apk` qua XHR (`X-CSRF-Token`), xóa bản phát hành APK |
| `GET /api/v1/check-update` | `releaseService.js`, `DownloadView.vue`, `AdminView.vue` | Lấy JSON 10 trường bản APK mới nhất cho `/download` và JSON preview trong Admin |

### Xác thực Wazo, hồ sơ và presence

| Lệnh và đường dẫn | Hàm hoặc lớp | Dữ liệu quan trọng |
| --- | --- | --- |
| `POST /api/auth/0.1/token` | `AuthService.refreshAccessToken` | Refresh body có `client_id`, `refresh_token`, `expiration`; đọc `data` hoặc payload token |
| `HEAD /api/auth/0.1/token/{token}` | `verifySessionHealth` | Status để kiểm chứng phiên; không cần JSON body |
| `GET /api/auth/0.1/status` | `probeWazoCertificate` | Kiểm tra kết nối TLS tới tổng đài Wazo |
| `GET /api/confd/1.1/users/{uuid}` (hoặc `/me`) | `synchronizeUserProfile` | `uuid`, tên, `lines`, phòng ban (`description`) |
| `GET /api/auth/0.1/users/{uuid}` | `ensureProfileEmail` | Đọc `emails` fallback |
| `GET /api/auth/0.1/users/{uuid}/sessions` và `DELETE .../sessions/{sessionUuid}` | `revokeOtherDeviceSessions` | Thu hồi phiên Wazo khác của tài khoản |
| `GET /api/auth/0.1/users/{uuid}/tokens` và `DELETE .../tokens/{clientId}` | `revokeOtherDeviceSessions` | Thu hồi token của `client_id` cũ khác |
| `PUT /api/chatd/1.0/users/{uuid}/presences` | `updatePresence` | Body `state` và `status`; trả boolean `res.ok` |

Token login/SDK session có nhiều dữ liệu hơn bảng này. Việc SDK gọi endpoint SIP/profile bên trong không được coi là URL trực tiếp do source Web khai báo. Khi kiểm tra SDK, đọc đúng phiên bản được lock, không chỉ so tên hàm.

### Danh bạ, yêu thích và nhóm gọi

| Lệnh và đường dẫn | Nơi gọi | Code nhận gì |
| --- | --- | --- |
| `GET /api/directory/contacts?...` | `ContactService.listPublishedContacts` | `items`, `total`, `offset`, `source_uuid` (qua FastAPI) |
| `GET /api/directory/departments` | `ContactService.listDepartments` | Danh mục bộ phận toàn nguồn |
| `GET /api/directory/members?ids=...` | `ContactService.hydrateContactsByUuid`, `ensureProfileEmail` | Bổ sung `email`/`dept` theo danh sách UUID |
| `GET /api/call-groups`, `POST`, `PUT .../id`, `DELETE .../id` | `callGroupsService.js` | Lưu/đọc/xóa nhóm gọi cá nhân trên backend |
| `GET /api/dird/0.1/directories/default/sources?backend=wazo` | `ContactService` (nhánh Dird) | `items`, nguồn đầu và `uuid` |
| `GET /api/dird/0.1/backends/wazo/sources/{uuid}/contacts?limit=1000` | `ContactService` | `items` hoặc schema mapper hỗ trợ |
| `GET /api/dird/0.1/directories/lookup/default?term=...` | `getOrLookupContact` | `items` hoặc bảng cột; tìm số/UUID trước khi gọi |
| `GET /api/dird/0.1/directories/favorites/default` | `fetchFavorites` | ID liên hệ/source |
| `PUT /api/dird/0.1/directories/favorites/{source}/{contactId}` và `DELETE` cùng đường | `setContactFavorite` | HTTP thành công rồi commit state |
| `GET /api/chatd/1.0/users/presences?user_uuid=...` | `loadPresencesForContacts` | `items` mảng hoặc object theo UUID |

### Điều khiển hội nghị

| Lệnh và đường dẫn | Hàm `CallControlApi` | Kết quả cho controller |
| --- | --- | --- |
| `GET /api/calld/1.0/users/me/calls` | `listActiveCalls` | `items` hoặc mảng các call |
| `POST /api/calld/1.0/users/me/conferences/adhoc` | `createConference` | `conference_id` hoặc `null` |
| `PUT /api/calld/1.0/users/me/conferences/adhoc/{conferenceId}/participants/{callId}` | `addConferenceParticipant` | Boolean HTTP |
| `DELETE /api/calld/1.0/users/me/conferences/adhoc/{conferenceId}` | `deleteConference` | Boolean HTTP |
| `DELETE /api/calld/1.0/users/me/calls/{callId}` | `hangupServerCall` | Boolean HTTP |

Việc quay số thông thường hiện dùng `sdk.Phone.call`. Android có khai báo `POST /api/calld/1.0/calls` trong file tham khảo, nhưng không có nghĩa Web đang gọi endpoint đó cho mọi lần bấm Gọi.

### Lịch sử và socket

| Lệnh và đường dẫn | Nơi gọi | Dữ liệu / kết quả |
| --- | --- | --- |
| `GET /api/call-logd/1.0/users/me/cdr?limit=...&order=start&direction=desc[&from=...]` | `HistoryService.getHistory` | `items` CDR (`from` giới hạn 7 ngày gần nhất) |
| `WSS /api/websocketd/?token=...&version=2` | `EventConnection` | `subscribe`/`start` và envelope event |

Sổ này phục vụ tìm code và đối chiếu. Trước khi đổi endpoint, kiểm tra API reference của đúng môi trường, ACL và phản hồi thực. Không dùng bảng để tự cấp quyền hoặc thử lệnh ghi trên tổng đài thật ngoài phạm vi được giao.

## 20 Lộ trình đọc trong những ngày đầu

### Lần đầu, chỉ mở tám nơi

1. `frontend/index.html` và `src/main.js`: ứng dụng vào từ đâu.
2. `src/App.vue`: khung chung, điều hướng SSO và khi nào màn hình riêng tư xuất hiện/bị gỡ.
3. `src/router/index.js`: URL đi tới View nào (`/callback`, `/calls`, `/call-groups`, `/history`, `/admin`, `/download`).
4. `src/views/CallsView.vue`: các component được nối với command nào.
5. `src/components/call/DialerPanel.vue`: một nút bấm phát event như thế nào.
6. `src/components/contacts/DirectoryPanel.vue` và `ContactCard.vue`: cha giữ điều phối/bộ lọc, con phát hành động.
7. `src/services/calls/callService.js`: `startCall` kiểm tra gì trước khi dùng SDK.
8. `src/services/calls/phoneEvents.js`: SDK báo nghe máy thì dữ liệu/UI đổi ra sao.

Không cần đọc logger, mic meter, mapper và toàn bộ gọi nhóm trong ngày đầu nếu chưa sửa các phần đó. Dùng chương 17 để tra đúng file khi có việc cụ thể.

### Đi theo một thao tác cụ thể

- Đổi giao diện nút cúp: `ActiveCallPanel`. Đổi việc cúp: `CallsView.hangupCall` rồi `CallService.hangupCurrentCall`.
- Đổi quy tắc tải/debounce danh bạ: `useDirectoryResults`. Đổi response Dird/backend: `contactMapper`. Đổi endpoint: `contactService`.
- Sửa nhóm gọi đã lưu: `CallGroupsView` → `callGroupsService.saveCallGroup` → `smartCallApi.requestSmartCall`.
- Lỗi tải lịch sử hoặc phạm vi 7 ngày: `CallHistoryPanel.fetchHistory` → `HistoryService.getHistory` → `getRecentHistoryRange()` / `resolveHistoryLoadMessage()` / `loadError`.
- Hội nghị bị kết thúc nhầm: `wazoEventHandler` → kiểm tra conference ID/`call_id` → `CallService`; không sửa cách hiển thị danh sách thành viên.
- Dữ liệu phiên A hiện ở tài khoản B: xem `logout`/`sessionScope` và nơi commit sau `await`; không sửa bằng cách ẩn card trên UI.

### Khi thêm một chức năng

1. Xác định trang/component hiển thị nó; giữ logic lựa chọn của UI ở component phù hợp.
2. Nếu cần Wazo/backend, viết command ở service đang sở hữu nghiệp vụ hoặc helper trong `services/`; không tạo folder mới cho một hàm nhỏ.
3. Xác nhận endpoint/schema/quyền từ tài liệu, không suy giao thức IdP qua URL trình duyệt.
4. Sau `await`, kiểm tra phiên/thế hệ trước khi sửa state. Xác định cleanup cho listener/timer/stream.
5. Thêm ca kiểm thử có ý nghĩa cho lỗi hoặc race thực tế; không chỉ test lại cấu trúc source.
6. Chạy `npm run check` và `npm --prefix frontend run format:check`. Cập nhật phần luồng và API trong tài liệu này nếu hành vi thay đổi.

### Những việc phải thử với tổng đài thật

Single ID SSO/restore/logout hai thiết bị; cấp quyền mic; gọi/nhận/cúp (kể cả busy reject); nhiều nhánh hội nghị; host rời nhóm; lịch sử CDR 1 tháng từ Call-Logd; danh bạ PostgreSQL/Dird, `/admin` (gồm upload/xóa APK) và trang công khai `/download`. Các test hiện tại kiểm soát ranh giới để tái hiện timing, không tự thay cho môi trường này.

## 21 Cách đọc comment trong code

Comment đã được bổ sung trước các hàm có tên, method, getter/setter và computed của frontend. JSDoc trước hàm giải thích công việc, dữ liệu hoặc tài nguyên mà hàm sở hữu; comment `//` trong thân hàm giải thích lý do của các kiểm tra quan trọng. Các điểm `watch`/lifecycle cũng ghi rõ khi nào luồng chạy.

Khi đọc một chức năng, xem comment trước handler của View, rồi Ctrl+Click command service. Không cần đọc mọi helper ngay: chỉ đi tiếp vào phần liên quan tới việc đang sửa.

| Gặp kiểm tra | Hiểu vì sao cần nó | Nơi xem ví dụ |
| --- | --- | --- |
| Context/thế hệ sau `await` | Người dùng có thể logout, đổi tài khoản, cúp máy hoặc chọn dữ liệu khác trong lúc request còn chạy | `services/auth/sessionScope.js`, `services/calls/callService.js`, `services/data/historyService.js` |
| SIP ID/conference ID | Event cũ không được đổi session hoặc kết thúc cuộc gọi hiện tại | `services/calls/phoneEvents.js`, `services/realtime/wazoEventHandler.js` |
| `Gate Auth` còn bận/cleanup lỗi | Timeout không hủy side effect trong SDK; không cho hai lần xác thực ghi đè nhau | `services/auth/sdkAuthenticationGate.js` |
| UUID/host/member | Không tin tên hiển thị hoặc nội dung tag để tự cấp quyền | `services/realtime/wazoEventHandler.js` |
| HTTP ok và kết quả lỗi rõ ràng | Không báo thành công hoặc giả rỗng khi API thất bại hay chưa xác nhận | `services/common/smartCallApi.js`, `services/auth/adminApi.js`, `services/data/historyService.js` |
| Listener/timer/stream cần dọn | Component bị ẩn/hủy hoặc phiên đổi thì tài nguyên cũ không được tiếp tục tác động UI | `composables/useMicrophoneMeter.js`, `composables/useDirectoryResults.js`, `components/call/IncomingCallModal.vue` |

Đợt thêm comment được đối chiếu AST với snapshot: thân chương trình không đổi; template và CSS cũng được giữ nguyên. Nếu sửa logic sau này, cập nhật comment ngay trong cùng thay đổi để tránh tài liệu mô tả hành vi cũ.

> **Ghi chú lịch sử (20–23/11/2026):** Các mục từ chương 22 trở xuống được giữ lại để đối chiếu theo mốc thời gian cũ. Những phần nhắc tới `MessagesView`/`ChatService`, `LoginView`, luồng `idp-logout`, trạng thái `dnd` hay các mốc `143`–`185` test đã được thay thế bởi bản cập nhật hiện hành (xem các chương 1–21, [PROGRESS.md](refactor/PROGRESS.md) và [VERIFICATION.md](refactor/VERIFICATION.md)).

## 22 Các bản sửa mới và cách lần luồng — 20/11/2026

### A vẫn là host khi B thêm C

A gọi B tạo cuộc gọi outbound ở A và inbound ở B. B chọn C trong AddParticipantModal → CallsView.confirmAddParticipants → GroupCallService.addParticipantsToGroupCall. Vì B đang nhận cuộc gọi, service gửi ADD_REQ tới A thay vì tự gọi C. wazoEventHandler trên A kiểm tra UUID, peer hiện tại, trạng thái connected và host đích; A nâng thành nhóm rồi gọi/ghép C. A cúp thì yêu cầu giải tán/ngắt B/C; B hoặc C rời thì nhóm tiếp tục với A giữ host.

### Vì sao C nghe mà trước đây vẫn báo rời?

call_ended có thể chỉ kết thúc kênh SIP khi tổng đài chuyển vào ConfBridge. Nó không trực tiếp xóa người khỏi nhóm nữa. Chỉ participant_left của đúng conference_id/call_id mới cập nhật rời phòng. CallService giữ sự kiện kết thúc nhánh đã nghe trong queue của GroupCallService nếu REST đang ghép; khi REST xong mới quyết định giữ thành viên hay dọn nhánh lỗi. Reset/cúp vô hiệu queue và kết quả muộn.

### Kết nối SDK và phím số

CallService.connect gắn listener sau khi Phone.connect hoàn tất vì SDK xóa listener bên trong. Sự kiện REGISTERED phát sớm được bù bằng trạng thái đăng ký thật của inner phone; token không chứng minh SIP sẵn sàng. CallsView cập nhật số trước tiếng phím. CallToneService phát WAV ngắn qua HTMLAudio, không tạo AudioContext ở lần bấm đầu. Cần thử lại trên máy từng bị khựng để xác minh độ trễ thực tế.

### Badge ngoài menu và trong hội thoại

Event Web/Mobile → ChatService.handleIncomingMessage → chuẩn hóa UUID/room/người gửi → khử trùng → state.unreadByRoom. Sidebar đọc totalUnread, MessagesView đọc getUnreadCount(room.id). Tin của chính mình và lệnh quản trị đã xác minh không tăng số.

MessagesView gọi ChatService.setVisibleRoom, được điều phối bằng watcher/lifecycle cùng focus/visibility. Mở đúng phòng ở cửa sổ đang hiển thị xóa số; KeepAlive/tab ẩn hoặc màn hình khác vẫn nhận số. Khi F5 hoặc đăng nhập lại, Sidebar gọi ChatService.restoreUnreadNotifications để nạp cache và đối chiếu metadata phòng thật trước khi hiện tổng.

Theo ngoại lệ tạm đã chốt, localStorage chỉ lưu metadata bộ đếm theo host/UUID: ID phòng, UUID chưa mở và ID gần nhất để khử trùng. Không lưu nội dung tin nhắn. Logout giữ cache riêng nhưng dọn RAM, tài khoản khác không dùng chung số. Chưa đồng bộ trạng thái đọc với Mobile/trình duyệt khác và không tự biết toàn bộ tin tới khi Web tắt nếu server không phát lại. Ghim và read receipt vẫn bị bỏ.

Xem [đường dẫn file, cơ chế, 143 kiểm thử và bảng thử tổng đài](refactor/LATEST_FIXES_2026-11-20.md). Các phần trước mô tả lịch sử được hiểu theo cập nhật mới này khi có mâu thuẫn.


## Đồng bộ bổ sung hiển thị nhóm Web — 20/11/2026

Đã chuyển tiếp bản main d0dc85d vào refactor theo yêu cầu mới: tách groupConnectedExtensions/groupPendingExtensions, snapshot GROUP_STATE có revision, GROUP_SYNC khi incoming/accepted/reconnect. ActiveCallPanel chỉ đếm người đã kết nối, bỏ tiêu đề số cũ. Giữ ánh xạ ID B/C sau merge và dọn lời mời khi SDK lỗi/null/timeout. EventConnection báo mở socket qua callback được lắp tại createServices, không import ngược nghiệp vụ.

Kết quả hiện hành: 148/148 test (14 file), lint/architecture/build đạt; các số 143 ở mục trước là mốc trước bổ sung này. Đã gồm toàn bộ bản sửa trước về host, listener SDK, tiếng phím và badge lưu tạm. Chưa thử tổng đài thật; cả ba máy Web cần cập nhật cùng bản.


## Gọi từ hội thoại — 20/11/2026

MessagesView.startVoiceCall chỉ phát app-action/dial cho chat 1-1. App.onDial là nơi duy nhất chuyển route kèm number/autocall; CallsView nhận query và gọi CallService.startCall. Không gọi router.push('/calls') thêm lần nữa vì sẽ làm mất query tự gọi.

Chat nhóm (mốc 20/11): MessagesView lấy máy lẻ thành viên, bỏ chính mình/trùng số → GroupCallService.startGroupCall → ContactService.isContactAvailableForCall loại bận/đổ chuông/DND/offline/không xác định khả dụng (từ 02/12/2026 không chặn DND mà chỉ giữ hiển thị bận) → không còn ai: dừng; còn một: CallService.startCall; nhiều người: khởi tạo nhóm và mời các nhánh còn lại. Phần kiểm tra SIP, mic và phiên vẫn thuộc dịch vụ gọi. Người gọi ban đầu giữ host.

View chờ kết quả success trước khi chuyển màn hình/gửi thông báo chat; khóa bấm lặp và trả khóa trong finally. Giữ room ID lúc bắt đầu, kiểm tra session trước khi xử lý kết quả. Thông báo chỉ nói đã khởi tạo cuộc gọi, chưa khẳng định người được mời đã nghe máy. Bộ lọc dùng presence hiện có, cần xử lý cả trường hợp trạng thái đổi sau kiểm tra và tổng đài từ chối. Không thay đổi admin.

Kiểm chứng mới nhất: 155/155 test (14 file), lint/architecture/build/format đạt; còn cảnh báo chunk lớn. Test mới kiểm tra router thật giữ query, nhóm một/nhiều/không có người rảnh, bấm lặp, đổi phòng khi chờ, logout, hủy và exception. Chưa thử tổng đài thật. Khi test: chat 1-1 gọi được; nhóm chỉ mời người khả dụng; tất cả bận/offline thì ở lại màn hình chat; người chưa nghe máy không tính đã tham gia.

Danh bạ 2.000 người mới chỉ thảo luận, chưa code: phân trang API 50/lần, tìm tên/số trên server, presence chỉ cho trang đang xem và người sắp gọi; không bắt buộc polling toàn bộ danh bạ. Nguồn Wazo Dird có limit/offset/search/uuid theo tài liệu cục bộ, cần thử trên server thực tế. Chỉ cắt mảng sau khi tải toàn bộ sẽ giảm DOM nhưng không giảm dữ liệu mạng. Không đổi số cột để thay cho phân trang. Khi triển khai sau này phải giữ lookup UUID/máy lẻ độc lập với trang hiển thị để không làm hỏng chat, mời nhóm và xác minh thành viên; presence chia lô theo giới hạn máy chủ.


## Sửa mục 3, 4, 5, 7 — 20/11/2026

- MessagesView.loadRooms giữ danh sách/phòng trong RAM khi REST cập nhật nền, chỉ loading lần đầu nếu chưa có dữ liệu. selectRoom không che lịch sử có sẵn bằng spinner. KeepAlive vẫn đồng bộ server khi mở lại, WebSocket/badge và kiểm tra session giữ nguyên. Không lưu nội dung chat cục bộ, chưa giảm số REST request.
- LoginView chỉ hiện hướng dẫn kiểm tra chứng chỉ sau lỗi kết nối/TLS phù hợp; ẩn mặc định và khi thử lại. Lỗi HTTP/credentials/timeout chung/TypeError nội bộ không kích hoạt. Failed to fetch có thể là mạng, CORS hoặc TLS; hướng dẫn không khẳng định nguyên nhân. Link tab mới có noopener/noreferrer.
- ActiveCallPanel sửa SVG mic thường cho cân đối; giữ icon muted và emit mute. Nút thêm người dùng nền hover bán trong suốt giống các nút điều khiển trên nền tối.
- MessagesView bổ sung CSS btn-action bị thiếu (36x36, viền, nền, flex căn giữa và hover) theo bản gốc, khôi phục diện mạo nút gọi/video. Chưa triển khai gọi video.
- 158/158 test (14 file), lint/architecture/build đạt; format:check đạt. Test mới dùng DOM/KeepAlive thật với REST trì hoãn, lịch sử có sẵn và các nhánh lỗi đăng nhập. Còn cảnh báo chunk lớn. Chưa xác nhận giao diện trên môi trường tổng đài thật.
- Người dùng thử: chuyển qua lại Tin nhắn, mở phòng cũ, nhập sai mật khẩu và thử lỗi kết nối, mic bật/tắt và hover thêm người trong cuộc gọi, nút gọi/video ở header chat. Admin không đổi; danh bạ phân trang vẫn chỉ thảo luận. Giữ nguyên backend/doc của người dùng, không đưa vào commit.


## Tích hợp backend Single ID và cấp tài khoản Wazo — 20/11/2026

Backend hiện có FastAPI (main), cấu hình (config), Redis session/SQLite mapping (store), OIDC (oidc) và cấp phát Wazo (wazo). Frontend thêm nút Single ID ở LoginView, route/CallbackView công khai và singleIdApi; AuthService dùng chung completeAuthenticatedSession cho mật khẩu và token SSO. App không đưa callback về login trước khi hoàn tất. Vite dùng cổng 8800, proxy /api tới backend 8801.

Giữ luồng tham chiếu code → token → ID token claims, bổ sung state gắn browser và GETDEL, nonce/issuer/audience/exp/chữ ký/JWKS, PKCE, cookie HttpOnly/Secure theo origin, Origin/CSRF cho POST và no-store. Không trả token IdP về Web. Profile trong RAM, UUID/máy lẻ theo Wazo. Redis namespace riêng, SQLite lưu liên kết issuer/sub/tenant với Wazo UUID, không lưu password/token.

Tạo mới qua Confd POST user gộp auth/line/extension/SIP, password test 12345 theo yêu cầu, số ngẫu nhiên còn trống trong dải cấu hình, context internal và template global/webrtc được xác minh trên server, SIP secret riêng. Email đã có không tự reset password; hỗ trợ opt-in thử password cấu hình hoặc báo cần liên kết. Chưa có federation/token exchange Wazo tự giả định.

Kiểm chứng: 14 test backend; 167 test frontend/16 file, lint/architecture/build/format. Health/proxy thật ok, callback HTML 200, guest profile 401. Chưa gọi IdP/Wazo công ty từ môi trường này. Cần điền credential cấp phát và tenant Wazo; IdP/Redis cục bộ lấy chọn lọc từ bản tham chiếu vào .env bị ignore. Hai file dán trong backend/doc giữ nguyên và được bỏ khỏi Git vì chứa secret.

Xem [hướng dẫn vận hành backend](../backend/doc/README.md) để tra cách chạy, cấu hình và API.


## Host bị thu hồi phiên và cleanup nhóm — 21/11/2026

Logout giữ snapshot token SDK/conference ID/call ID trước khi vô hiệu phiên, gửi DELETE độc lập có timeout và không cập nhật state theo ACK muộn. Không dùng token mới trong storage. UI/cache/scope vẫn bị dọn ngay, SDK nhánh chính được hangup trước disconnect. Finalize trong logout không gửi REST lần hai.

Phiên mới chờ revokeOtherDeviceSessions trước kết nối SIP; nếu có session khác thì đọc calls của user, lấy bridges và thử DELETE adhoc bằng token mới trước revoke. Wazo xác minh user là host; 404 của bridge thường/nhóm tham gia được bỏ qua, không cúp nhánh người khác. Lỗi server hiển thị chưa xác nhận. Logout thành viên không giải tán nhóm.

Kiểm chứng: 172 test frontend/17 file, lint/architecture/build/format đạt; bản gốc 124 test/build. Có ca token cũ 401 nhưng token mới dọn nhóm trước revoke, ACK muộn không phục hồi phiên và cuộc gọi mới không bị dọn. Chưa thử Wazo thật. Hai máy Web phải cập nhật; client cũ/Android chưa tích hợp và mất mạng hoàn toàn cần phối hợp server để bảo đảm tuyệt đối. Race server đang tạo hội nghị chưa trả ID còn cần thử tổng đài, không khẳng định đã cover mọi tình huống offline.

Theo yêu cầu rõ ràng của người dùng ngày 21/11/2026, backend/.env được đưa lên Git (ngoại lệ thay hướng dẫn ignore trước đây); chứa credential thật và người đọc repo/lịch sử Git có thể lấy được. Chỉ file này được cho phép track, không đưa hai bản dán tham chiếu hoặc các mật khẩu dịch vụ khác lên Git. backend/main.py đang có thay đổi của người dùng được giữ nguyên và không stage trong commit này.


## Logout Single ID để đổi tài khoản — 21/11/2026

Callback có nút Đăng xuất Single ID / Đổi tài khoản. Nút đăng nhập chỉ có khi chưa có hồ sơ, không còn gây hiểu nhầm rằng login lại sẽ xóa phiên SSO. Khi đã vào /calls bằng Single ID, nút logout trên header cũng dùng luồng IdP này. Login mật khẩu vẫn logout Wazo như trước.

Backend lưu ID token đã xác minh trong Redis cùng thời hạn phiên để làm id_token_hint; GET user_info vẫn không trả token đó. POST /api/auth/idp-logout yêu cầu Origin/CSRF, tạo ticket cookie HttpOnly sống 60 giây và xóa phiên backend. Web dọn SDK rồi điều hướng cửa sổ tới GET /api/auth/idp-logout/continue. Endpoint GETDEL một lần trả 302 tới end_session_endpoint lấy từ discovery với id_token_hint và post_logout_redirect_uri, giống logic logout mẫu. Không dùng fetch để theo redirect logout tới IdP.

SMARTCALL_IDP_LOGOUT_REDIRECT được lấy từ ONEAI_IDP__LOGOUT_REDIRECT trong mẫu; mặc định origin + /logout. Đường dẫn này cần được IdP cho phép. Web /logout chuyển về /login. Phần router.isReady trước mount cũng được đưa vào source để không mất sửa khởi động callback khi lấy code mới.

Phiên tạo trước bản sửa chưa có id_token_hint: chọn Về trang đăng nhập rồi Single ID một lần để tạo phiên mới, sau đó bấm logout/đổi tài khoản. Thiếu end_session_endpoint hoặc handoff hết hạn sẽ hiện lỗi, không giả báo đã logout IdP. Việc IdP có hiển thị form mật khẩu sau logout còn phụ thuộc chính sách SSO tích hợp của máy chủ; cần thử trên hệ thống công ty.

Kiểm chứng: 18 test backend và 175 test frontend/17 file; lint, architecture, build và format đạt. Chưa gọi logout IdP thật. Giữ nguyên đoạn chạy uvicorn trực tiếp do người dùng thêm trong backend/main.py ở working tree, không đưa đoạn đó vào commit tính năng.


## Tenant cha/con, recurse và create_user — 21/11/2026

Đã đối chiếu dữ liệu Postman do người dùng cung cấp: tài khoản điện thoại và context internal thuộc tenant 0e9ab2d3-5a36-4c35-b1de-91e06ddde771. Context thật là ctx-lancompany-internal-45609ff7-078d-4513-ba32-2f89e8cf7bf5, user_ranges 1000–1999. backend/.env được cập nhật đúng các giá trị đó; credential đã có giữ nguyên.

recurse=false chỉ đọc tenant chọn bởi Wazo-Tenant (hoặc tenant mặc định của token nếu không có header). recurse=true thêm các tenant con mà token được phép nhìn thấy. Nó không cấp thêm ACL, không phải phân trang, không quyết định tenant nhận POST. Token admin có thể ở tenant cha, khác tenant chứa điện thoại; không nên mặc định gán metadata.tenant_uuid làm tenant cấp phát nếu user/context ở tenant con.

Backend phân biệt WAZO_TENANT_UUID (tenant cấp phát, luôn gửi header khi đọc/ghi Confd) và WAZO_AUTH_TENANT_UUID (tùy chọn lúc xin token; để trống dùng tenant mặc định của credential). Các API list user/context/template/extension gửi recurse=true và bỏ view=full theo kết quả máy chủ của người dùng. Khi chọn tài nguyên vẫn kiểm tra tenant_uuid nếu server trả trường này: không chọn context/template/user khác tenant; email chỉ tồn tại ngoài tenant báo WAZO_EMAIL_OTHER_TENANT thay vì tự tạo trùng.

create_user được viết rõ từng bước, thay các tên s/c/used/free/selected bằng biến có nghĩa, tách authentication_payload, sip_endpoint_payload, extension_payload, line_payload và create_user_payload. Trước khi POST kiểm tra context enabled, template UUID, số chưa dùng và phần giao giữa kho cấu hình với user_ranges. SIP password vẫn ngẫu nhiên riêng; password đăng nhập giữ cấu hình test do người dùng yêu cầu. Không retry POST mù.

Cấu hình xác nhận:
~~~dotenv
SMARTCALL_WAZO_TENANT_UUID=0e9ab2d3-5a36-4c35-b1de-91e06ddde771
SMARTCALL_WAZO_CONTEXT=ctx-lancompany-internal-45609ff7-078d-4513-ba32-2f89e8cf7bf5
SMARTCALL_WAZO_EXTENSION_MIN=1000
SMARTCALL_WAZO_EXTENSION_MAX=1999
SMARTCALL_WAZO_AUTH_TENANT_UUID=
~~~

Postman: lấy token bằng Basic Auth tài khoản cấp phát; đọc GET /api/confd/1.1/users hoặc /contexts với X-Auth-Token, Wazo-Tenant là tenant đích ở trên, Params recurse=true, limit=100, offset=0. Không dùng view=full. Có thể so sánh recurse=false/true với cùng header để thấy phạm vi tenant; token không có quyền tenant đích vẫn lỗi, recurse không vượt phân quyền. Nếu đổi Wazo-Tenant sang tenant cha thì POST vẫn tạo ở cha, dù GET đệ quy thấy context con; không dùng cấu hình đó để cấp user.

Kiểm chứng: 24/24 test backend, pip check đạt. Có regression query recurse/no full, auth tenant khác target, context/user khác tenant, giới hạn và hết user_ranges. Test dùng transport giả, chưa gọi Wazo thật. Frontend không thay đổi. Giữ nguyên backend/main.py của người dùng. Khi cập nhật máy công ty, giữ credential Wazo đã điền trong .env và áp dụng các dòng tenant/context/kho số trên, rồi khởi động lại backend.

Nguồn: https://raw.githubusercontent.com/wazo-platform/wazo-confd/master/wazo_confd/helpers/restful.py (_build_tenant_list và build_tenant).


## Username auth từ email cố định — 21/11/2026

Theo xác nhận của người dùng, email công ty là duy nhất và không thay đổi. Tài khoản Wazo tạo mới lấy phần trước @ của email làm auth.username, chuẩn hóa chữ thường và bỏ khoảng trắng đầu/cuối. Ví dụ vhung99.nguyen@samsung.com → vhung99.nguyen. Không dùng replace chuỗi samsung.com, không tự thêm hậu tố hoặc hash khi trùng username. Domain vẫn do kiểm tra email của OIDC và SMARTCALL_ALLOWED_EMAIL_DOMAINS kiểm soát; không thay đổi allowlist trong lượt này.

Mapping SQLite vẫn có khóa issuer/sub + tenant và lưu user_uuid/username thật. Tài khoản đã có mapping tiếp tục dùng username cũ sso_..., không tự đổi tên trên server. Khi khôi phục tài khoản SmartCall đã tồn tại nhưng mất mapping, đọc auth username thật theo UUID nếu danh sách Confd không trả auth; không đoán username mới từ email cho user cũ.

Username auth dùng cho xin token API Wazo, không phải máy lẻ. SIP vẫn có credential riêng như trước. Thay đổi quy tắc này chưa sửa hoặc xác nhận nguyên nhân lỗi SIP Unregistered đã báo. Tài khoản đã tạo không tự được cấp lại khi xóa trên Wazo: cơ chế phục hồi mapping 404 là vấn đề riêng còn tồn đọng.

Nếu POST tạo user trả 409, backend báo WAZO_CREATE_CONFLICT, yêu cầu kiểm tra username/auth còn sót hoặc máy lẻ trùng. Không tự liên kết chỉ vì username trùng, không reset mật khẩu, không đổi sang username có hậu tố; kiểm tra uniqueness cuối cùng do Wazo thực thi, kể cả khi có công cụ khác tạo đồng thời.

Kiểm chứng: 29/29 test backend, pip check và git diff --check đạt. Có kiểm thử local-part chứa dấu chấm/số, username legacy trong mapping, khôi phục username cũ khi thiếu inline auth, email sai và xung đột tạo user. Chưa gọi Wazo thật. Frontend không thay đổi; giữ nguyên phần backend/main.py do người dùng tự sửa.


## SIP endpoint, reconnect và công cụ mapping — 21/11/2026

Payload tạo mới thêm endpoint_sip.name = SIP auth username để SDK dùng SIP URI nhất quán với tên endpoint. Tài khoản managed cũ được đọc endpoint chính dạng merged; chỉ PUT name nếu đang lệch, không đổi password/template. Chưa xác minh REGISTER trên Wazo công ty nên không coi giả thuyết tên endpoint là nguyên nhân duy nhất đã chứng minh.

Frontend gộp nhiều UNREGISTERED thành một task reconnect, hủy timer/quyền tiếp tục khi REGISTERED hoặc disconnect/logout, kiểm tra context trước khi dùng kết quả health check. Chặn quay số khi SIP chưa registered hoặc vừa mất đăng ký trong lúc tra cứu; không phát ringback/SDK call trong trường hợp đó. Log tạo SIP session chỉ là INFO đang chờ phản hồi, không báo tổng đài đã chấp nhận.

Mapping có UUID trả 404 được tìm lại qua email rồi tạo nếu cần. Chỉ thay liên kết sau khi đã có user/username hợp lệ; SQLite kiểm tra UUID cũ trong UPDATE để không ghi đè concurrent edit. Lỗi 401/403/timeout vẫn dừng. Không tự xóa tài khoản auth hoặc tài nguyên còn sót trên Wazo.

Công cụ backend/manage_identity_db.py hỗ trợ list/add/delete, đọc đúng Settings.database_path, lọc tenant/username, hiển thị issuer/sub riêng; INSERT không ghi đè và DELETE có tenant+UUID. Tự backup bằng SQLite API trước ghi. Công cụ chỉ chỉnh DB, không gọi API Wazo/IdP/Redis; cần dừng backend khi sửa để test. Xem [hướng dẫn quản lý SQLite](../backend/doc/README.md#7-quản-lý-cấu-hình-và-liên-kết-sqlite).

Kiểm chứng: 38/38 test backend, 178/178 test frontend (17 file), lint/architecture/build/format:check/pip check đạt. Có test CAS SQLite, khôi phục UUID 404, lỗi 403 không tạo lại, payload name và sửa endpoint legacy không sửa credential, CLI backup/unique/delete đúng tenant, reconnect gộp/hủy/health trả muộn và SIP_NOT_READY. Build còn cảnh báo chunk lớn đã có. Không gọi server thật; giữ nguyên backend/main.py do người dùng tự sửa.


## Thay luồng department bằng description Wazo, bỏ avatar — 21/11/2026

Theo yêu cầu mới, commit 03397d2 đảo ngược toàn bộ commit 0f2dbdd (hồ sơ dùng chung/avatar). Đã bỏ EmployeeAvatar, proxy ảnh, cấu hình employee_photo_url, API directory-profiles và code lưu/đọc bảng directory_profiles. Giữ nguyên các sửa SIP, username email, phục hồi mapping và công cụ SQLite từ các commit trước. Nếu máy đã có bảng directory_profiles do chạy bản cũ, code mới không dùng bảng đó; không tự DROP dữ liệu đã tồn tại. Bảng identities vẫn phục vụ liên kết Single ID–Wazo.

Luồng mới: department từ hồ sơ IdP đã xác thực được chuẩn hóa khoảng trắng và gán vào description của user Confd. Tài khoản tạo mới gửi description trong cùng POST /api/confd/1.1/users. Tài khoản đã có được PUT /api/confd/1.1/users/<uuid> với duy nhất JSON {"description": "<department từ IdP>"}, sau khi token đăng nhập được xác nhận đúng UUID liên kết. Chỉ ghi khi department có dữ liệu và khác description hiện tại; không xóa mô tả cũ nếu IdP thiếu department. Nếu PUT thất bại, thu hồi token user vừa cấp và trả lỗi, không báo đã hoàn tất. Đồng bộ department có thể thay nội dung description cũ vì field này nay được quy ước là bộ phận cho tài khoản đăng nhập Single ID; không đụng username/password/line/userfield.

API được dùng là Confd /api/confd/1.1/users/<uuid>, vì schema User có description; không tự suy rằng /api/auth/user/uuid là cùng tài nguyên hoặc đồng bộ sang Auth. Khi kiểm tra Postman nên GET chính endpoint Confd này với X-Auth-Token và Wazo-Tenant đúng. Trường userfield tiếp tục là marker liên kết, không phải phòng ban.

Frontend ưu tiên description trong mapper contact và hồ sơ đăng nhập, không dùng userfield làm department. Vẫn nhận alias department/society/title từ nguồn Dird cũ khi description chưa có. Nếu Dird chưa trả description, ContactService đọc danh sách user Confd trực tiếp bằng token user, có recurse=true và phân trang 100, ghép theo UUID; dừng khi đã tìm đủ liên hệ cần bổ sung hoặc hết dữ liệu (giới hạn 10.000 user cho lượt đọc). Nếu không có quyền Confd, giữ danh bạ Dird và ghi log cảnh báo; không dùng admin token ở Web. Muốn không phát thêm lượt GET Confd, cấu hình nguồn Dird trả description trực tiếp. Search và chip phòng ban tiếp tục dùng contact.dept đã ánh xạ description. Badge chọn tất cả đếm đúng toàn bộ danh bạ đang hiện.

Cách test:
1. Pull nhánh refactor, khởi động lại backend/frontend và đăng nhập Single ID lại.
2. Trong Postman: GET https://<wazo>/api/confd/1.1/users/<UUID> với X-Auth-Token và Wazo-Tenant; description phải là department IdP, ví dụ AI Transformation Part(SDV).
3. Dùng Web/tài khoản khác lấy danh bạ, lọc hoặc tìm theo bộ phận. Dữ liệu nằm trên Wazo nên không phụ thuộc dùng chung file SQLite hồ sơ của bản đã bỏ. App muốn có department thì đọc description từ user Confd hoặc nguồn Dird có field này.
4. Tài khoản cũ chưa đăng nhập Single ID lại chưa được cập nhật tự động hàng loạt. Avatar quay về chữ viết tắt như trước.

Kiểm chứng: 43/43 test backend, 185/185 test frontend (18 file), lint/architecture/build/format:check/pip check đạt. Có test description tạo mới, cập nhật tài khoản cũ, bỏ qua trùng/rỗng, token sai không ghi, lỗi PUT thu hồi token, mapper/search/filter và fallback Confd có guard phiên. Chưa gọi ghi tài khoản thật trên Wazo công ty trong lượt này. Build còn cảnh báo chunk lớn đã có. Đoạn uvicorn người dùng thêm trong backend/main.py được giữ ngoài commit.

Nguồn API: https://raw.githubusercontent.com/wazo-platform/wazo-confd/master/wazo_confd/plugins/user/schema.py (description) và https://raw.githubusercontent.com/wazo-platform/wazo-confd/master/wazo_confd/helpers/restful.py (PUT partial).

## Lời từ chối, nút Thêm người và đường nghe nhóm — 23/11/2026

| Tình huống | Âm thanh trên Web | Nút Thêm người |
| --- | --- | --- |
| A gọi B, B từ chối và Wazo phát thông báo trên nhánh A–B | A nghe lời tổng đài | Khóa |
| A gọi B, B bắt máy | A và B đàm thoại | A mở nút sau khi Calld xác nhận đúng người. B mở nút sau ACK nhận máy |
| A gọi B và C, B bắt máy, C từ chối | Đường thoại A–B tiếp tục. Web tắt tiếng audio riêng của C và không đưa nhánh C vào hội nghị | Mở khi A đã có người đối thoại |

- `phoneEvents.js` xử lý ACK của SDK. Với cuộc gọi 1-1, `CallService` đọc `GET /api/calld/1.0/users/me/calls` và nhận `call_answered`/`call_updated` để xác nhận nhánh theo `sip_call_id`, `bridges` và đối tác trong `talking_to`. `CallsView` lấy quyền mời từ `GroupCallService` để cập nhật nút và kiểm tra lại khi người dùng thao tác.
- `wazoPhone.js` tắt tiếng thẻ audio của nhánh nhóm trước khi SDK gắn stream. `GroupCallService` kiểm tra Calld để chọn đường nghe, rồi đợi API hội nghị xác nhận ghép mới cập nhật số người đã kết nối. SIP có thể trả lời để phát thông báo dù chưa xác nhận được người đối thoại.
- Khi nghiệm thu với ba thiết bị, nghe ở cả A và B trong lúc C từ chối. Nếu Wazo trộn lời thông báo vào chính luồng thoại A–B tại máy chủ, cần kiểm tra đường phát trong dialplan vì Web chỉ điều khiển được từng luồng SIP mà nó nhận.
