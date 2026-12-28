# Nhật ký refactor SmartCall Web

## Đổi thẻ `Người đã online` sang `Số người sử dụng` từ CDR Wazo

- Rollback các chỉnh sửa local chưa push ở `backend/store.py` và `backend/usage_listener.py` về `origin/codex/refactor-architecture` để không giữ logic ghi `online` thừa.
- Bổ sung `WazoDirectoryDB.call_active_user_statistics()` đọc `public.call_logd_call_log` và `public.call_logd_call_log_participant` (loại `blocked IS TRUE`): tính duy nhất `(tenant_uuid, user_uuid)` cho người gọi đi (`role = 'source'`, mọi kết cục) và người nhận đã nhấc máy (`role = 'destination'` và `answered IS TRUE`). Người chỉ bị gọi nhỡ hoặc từ chối cả ngày mà không gọi lại không được tính.
- Dùng `GROUPING SETS ((c.date), ())` lấy cả số từng ngày Việt Nam lẫn tổng kỳ duy nhất trong một lần truy vấn, không cộng dồn các ngày. `activity_statistics()` trả nhóm `active_users` độc lập với `calls` để lỗi một truy vấn không che các thẻ còn lại; giữ nguyên `online.users_online` cũ trong API và giữ nguyên thẻ **Lượt gọi nhỡ** trên lưới 3×3.
- Cập nhật `statisticsMetrics.js` và từ điển `vi`/`en`/`ko` hiển thị **Số người sử dụng** (`Active users` / `사용자 수`) trên thẻ thứ tư, bảng nhiều ngày và bảng sao chép Excel. Tính lại đúng cho cả các ngày quá khứ (`17/12 → 28/12`: đối chiếu thực tế trên DB công ty đạt `990` người duy nhất, `112/20.818` cuộc ≈ `0,54%` thiếu `source` `user_uuid`).

## Tổng thời gian đàm thoại theo ngày

- Đọc `date_answer` và `date_end` trong PostgreSQL Wazo ở chế độ chỉ đọc. Gộp phần khoảng kết nối chồng lên nhau theo tenant và `conversation_id`, giữ riêng hội thoại đồng thời và tách phần qua 00:00 theo giờ Việt Nam. Quy tắc ngày bắt đầu của **Tổng cuộc gọi** giữ như trước.
- Cộng giây thực trước rồi mới làm tròn `ROUND(SUM(seconds))::bigint` ở tổng ngày để tránh lệch tích lũy trên hàng nghìn cuộc gọi và giữ số nguyên an toàn khi dán vào Excel ở mọi ngôn ngữ.
- Tách truy vấn thời lượng khỏi số đếm cuộc gọi. Khi thời lượng không xác định được, API trả `talk_seconds: null` cho ngày liên quan và cho tổng kỳ, đồng thời ghi log cảnh báo số dòng thiếu `conversation_id` / lỗi `date_end` (không ghi UUID hay máy lẻ). Nếu truy vấn thành công và không có khoảng kết nối trong ngày, ngày đó có 0 giây.
- Thẻ thứ chín và bảng ngày hiển thị giờ:phút:giây (chặn giá trị âm, chuỗi rỗng, `NaN`/`Infinity`). Bảng sao chép giữ số giây nguyên với tiêu đề có đơn vị để Excel cộng được. Thẻ xếp 3×3 trên desktop và hai cột trên màn hình nhỏ; ô số trong bảng dùng `tabular-nums`.
- Đã đối chiếu trực tiếp CDR công ty (chỉ đọc): `call_logd_call_log` có 26 cột và không có `duration`; ngày 27/12 có `0` dòng `date_end` lỗi, `0` dòng thiếu `conversation_id`, `1.104/1.104` dòng kết nối duy nhất theo `(tenant_uuid, conversation_id)`. Trên `public.cel` (~60 ngày, `28.296` lượt `BRIDGE_ENTER`), cả `61` bridge `softmix` đều chỉ có `1` `linkedid` (`0` bridge ≥ 2 `linkedid`), `64/13.927` `simple_bridge` có `2` `linkedid` (2 cặp mẫu chỉ tạo 1 dòng CDR); 30 ngày gần nhất có `0` cặp chồng giờ cùng `conversation_id` và `19` cặp `simple_bridge` song song khác `conversation_id` (~0,6 cặp/ngày). Giữ nguyên cách gộp theo `(tenant_uuid, conversation_id)` để phủ đủ 366 ngày, không phụ thuộc chu kỳ dọn `cel` 60 ngày và khớp `Tổng cuộc gọi`. Chưa đo `EXPLAIN ANALYZE` cho khoảng dài 366 ngày trên DB công ty.

## Ghi nhận hồ sơ Web sau khi Android đăng nhập

- Sau khi Android xác thực với Wazo thành công, backend duyệt hồ sơ đăng ký Web đang chờ của cùng email và tenant với người duyệt `smartcall-android`. Chỉ cập nhật hồ sơ đã có và còn chờ. Nếu PostgreSQL tạm lỗi khi ghi phê duyệt, phiên Android vẫn được trả về và lần đăng nhập sau sẽ thử ghi lại.
- Web đăng nhập qua Single ID có thể dùng tài khoản Wazo đã được cấp trên cùng site, kể cả khi hồ sơ đăng ký còn chờ. Admin đọc lại trạng thái khi bấm vào tab hoặc nút Làm mới.

## Làm mới hàng chờ Admin và lưu lịch sử từ chối

- Khi vào console, Web đọc hai hàng chờ để hiển thị số yêu cầu trên thanh tab. Bấm vào Phê duyệt, Chuyển site hoặc nút Làm mới chỉ đọc lại danh sách tương ứng, giữ bộ lọc, từ khóa và trang hiện tại. Hai danh sách không tải định kỳ.
- Sau khi Android hoàn tất chuyển V1 sang V3, hồ sơ đăng ký ở V1 rời hàng chờ và hồ sơ chuyển site xuất hiện trong Đã xử lý với người xử lý `smartcall-android`. Chuyển site và từ chối chuyển site dùng cùng khóa danh tính để tránh ghi đè khi hai thao tác đến đồng thời.
- Thêm Đã từ chối cho Phê duyệt và Chuyển site. PostgreSQL lưu riêng lịch sử từ chối hồ sơ đăng ký kể từ phiên bản này. Hồ sơ mới của cùng email vẫn vào hàng chờ như trước nếu tài khoản chưa có trên Wazo.

## Thử lại khóa cấp phát 15 giây thống nhất cho toàn bộ luồng dùng khóa kho số

- Dùng `PROVISION_LOCK_RETRY_DELAYS_SECONDS = (0.25, 0.5, 0.75, 1.0, 1.0, 1.5, 2.0, 2.0, 2.0, 2.0, 2.0)` trong `backend/wazo.py`, tương ứng 11 lần thử lại và 15 giây chờ giữa các lượt.
- Áp dụng chung `_acquire_provision_lock()` cho cả 5 luồng giữ khóa `provision:<tenant_uuid>`: `_create_mobile_account()`, `execute_site_change()` (Android & Admin, luôn nhả `site_lock` khi lỗi hoặc `CancelledError`), `provision()` (Web), `create_admin_user()` và `delete_admin_user()`.
- Web giữ khóa danh tính dùng chung với luồng chuyển site rồi đọc lại phân bổ. Nếu tài khoản đã chuyển sang khu vực khác trong lúc chờ kho số, Web trả `SITE_CHANGE_REQUIRED` với thông tin mới. Nếu danh tính đang được chuyển, Web trả `SITE_CHANGE_BUSY` và nhả khóa kho số.
- Mỗi payload Android chỉ dùng một lần. Nếu API trả `409 WAZO_PROVISION_BUSY`, App chờ ngắn rồi đăng nhập lại bằng payload mới. Xem [Tài liệu App](../TAI_LIEU_API_PUBLIC_CHO_APP.md).

## Nút xóa và tự tìm trong Admin

- Ô Danh bạ, nhóm gọi, Lịch sử và các ô tìm kiếm trong Admin dùng nút X nét đỏ nằm bên phải trong ô nhập. Bấm X xóa từ khóa và đưa focus về ô nhập.
- Tra cứu người dùng trong Admin tiếp tục tìm sau khi ngừng gõ. Lịch sử Phê duyệt, lịch sử Chuyển site và ô Sự cố tự tìm sau 300 ms, về trang đầu khi đổi từ khóa. Ô Sự cố tìm theo bộ lọc đã áp dụng. Nút Lọc gửi các lựa chọn site, nhóm và thời gian trong form.

## Vòng tải Admin và bộ lọc Lịch sử

- Nút tải Admin giữ căn giữa cho vòng xoay chung trong khi chờ phản hồi.
- Lịch sử phân loại theo ba nhóm riêng: gọi đến đã nghe, gọi đi và gọi đến bị nhỡ. Danh sách, số trên tab, icon và bộ lọc của service dùng cùng một quy tắc.

## Làm mới trạng thái Admin theo yêu cầu

- Phần Trạng thái hiện tại có nút Làm mới riêng. Lượt bấm đọc lại trạng thái Chatd của site đang chọn. Khi mở tab hoặc đổi site, phần này chờ người dùng bấm nút. Báo cáo theo ngày có nút riêng và vẫn tải khi mở tab.
- Gỡ bộ hẹn giờ, listener khi đổi tab trình duyệt và cache ngắn hạn của phần trạng thái Admin. Lượt đang chờ bị hủy khi đổi site hoặc rời tab.

## Tab Lịch sử trong Gọi điện & Danh bạ

- `CallHistoryPanel` là nội dung của tab thứ năm, giữ icon, giới hạn 50 bản ghi trong 7 ngày và tra hồ sơ theo UUID. Khung danh bạ giữ chiều cao hiện có, phần danh sách lịch sử tự cuộn. Bộ lọc được giữ khi chuyển tab và bộ lắng nghe CDR dừng khi tab bị ẩn.
- Thanh bên bỏ mục Lịch sử. Link `/history` mở `/calls?tab=history`. Lệnh Gọi lại phát số/UUID cho `CallsView` dùng cùng luồng với bàn phím.

## Thống kê cuộc gọi, tổng trạng thái và banner cuộc gọi đến

- Banner Windows chỉ báo cuộc gọi đến. Bấm banner chỉ đóng thông báo và chặn hành động mặc định của tab. Worker không tìm tab để focus và không giữ dữ liệu điều hướng trong banner.
- Thống kê Admin chỉ hiện số online/offline theo site và nhắc khi thiếu dữ liệu. API trả tổng thay cho danh sách, bỏ lọc trạng thái, phân trang và lượt đếm tổng tài khoản trùng với báo cáo ngày. Backend vẫn đọc Chatd để xác định trạng thái hiện tại. [SQL đối chiếu DBeaver](DOI_CHIEU_TRANG_THAI_SQL.md)
- Cuộc gọi đi đếm mỗi cuộc nội bộ có máy lẻ nguồn một lần theo tenant và mã hội thoại. Các CDR thiếu participant nguồn vẫn được tính. Lượt đã nghe và lượt nhỡ tiếp tục đếm theo người nhận, với nhãn tương ứng trên màn hình và bảng sao chép.
- Danh bạ Web lọc bộ phận trước khi sắp xếp và chuẩn hóa những trường còn lại. Chọn bộ phận mà không nhập từ khóa tiếp tục tải cả bộ phận. Tìm có từ khóa giữ giới hạn hiển thị hiện tại. Yêu cầu hết thời gian nhận cảnh báo riêng.

## Lối tắt Quản trị trong màn hình gọi

- Thanh điều hướng có mục Quản trị dưới Lịch sử cuộc gọi cho phiên Web được backend xác nhận có vai trò `admin` hoặc `super_admin`. Backend lấy email từ phiên Single ID, đối chiếu bảng `admin_users` và chỉ trả quyền hiển thị nếu tài khoản có UUID liên kết. Frontend kiểm tra UUID khớp phiên gọi trước khi hiện mục.
- Lối tắt mở `/admin` trong tab mới. Trang quản trị dùng luồng Single ID và kiểm tra quyền ở backend như trước. Lỗi tra quyền hoặc phiên Single ID hết hạn khi tải màn gọi làm lối tắt ẩn, người dùng vẫn dùng màn gọi theo phiên hiện tại.

## Tổng tài khoản theo ngày và căn phím số 1

- Backend lưu mẫu tổng tài khoản V1 và V3 vào dòng ngày/site hiện có của `usage_daily`, mỗi 5 phút và thêm một lần ngay trước nửa đêm Việt Nam. Mỗi dòng giữ mẫu mới nhất trong ngày. Tác vụ chạy cả khi Admin đóng và bước chốt hoạt động vẫn giữ nguyên dữ liệu tài khoản đã ghi.
- Bảng theo ngày và nội dung sao chép có thêm Tổng tài khoản. Hôm nay đọc số hiện có, ngày cũ đọc số đã lưu. Thẻ tổng hiển thị số của ngày cuối kỳ. Dấu `—` biểu thị ngày chưa có mẫu đủ cho site đã chọn.
- Phím `1` có dấu chấm trên dòng ký tự phụ để thẳng hàng với các phím khác. Thao tác bấm vẫn nhập số `1`.

## Mức âm thanh Web và nhãn cuộc gọi nhỡ

- Tăng chuông đến và tiếng chờ gọi đi. Luồng giọng thoại chính và thẻ phát dự phòng dùng mức `1` của trình phát Web. Khi xin mic, Web đề nghị trình duyệt tự cân mức thu nếu thiết bị hỗ trợ. Âm lượng thiết bị và bộ trộn Windows do người dùng điều khiển.
- Lịch sử dùng nhãn **Cuộc gọi nhỡ** và màu đỏ cho tên, bộ phận và nhãn của dòng gọi nhỡ. Nền thẻ, chiều gọi trong dữ liệu và bộ lọc vẫn theo quy tắc hiện hành.

## Các bước triển khai banner cuộc gọi trước khi bỏ điều hướng

- Thêm lựa chọn thông báo trong Cài đặt. Khi tab SmartCall mất tiêu điểm và nhận cuộc gọi, tab gửi một banner hệ thống qua Service Worker. Bấm banner chỉ đưa đúng cửa sổ và tab đã gửi banner lên trước, sau đó sử dụng popup Nghe máy và Từ chối của phiên đang có.
- Dọn banner khi hết đổ chuông, quay về tab, đóng trang hoặc tắt thông báo. Service Worker chỉ xử lý banner và chọn tab hiện có, không chặn request hay tạo phiên gọi.
- Quyền và lựa chọn Bật được lưu ngay trong Cài đặt. Khi trình duyệt từ chối đăng ký Service Worker, SmartCall thử hiện banner trực tiếp từ tab đang đổ chuông. Console ghi lỗi worker để kiểm tra HTTPS hoặc tệp tĩnh lúc triển khai.
- Chuẩn bị worker từ lúc mở trang hoặc bật thông báo. Nếu có cuộc gọi trong lúc worker chưa sẵn sàng, hiện banner từ tab ngay và không tải ảnh cho banner đó. Cú bấm banner trực tiếp chặn hành động mặc định và chỉ yêu cầu focus cửa sổ đang có cuộc gọi.
- Gửi banner ngay khi trạng thái SIP báo đổ chuông và bỏ ảnh tải qua mạng cả trên luồng worker. Trong cùng khoảng đổ chuông, mã SIP đã phát banner được giữ để sự kiện lặp không hiện lần hai. Bản triển khai đã bỏ nhật ký đo độ trễ và phản hồi đo từ worker. Console vẫn báo khi trình duyệt từ chối quyền, worker hoặc banner.

## Xác minh liên hệ gần đây

- Màn Gọi điện và Danh bạ xác minh tối đa 10 UUID khi mở lại danh sách Gần đây hoặc lấy lại focus. Backend trả hồ sơ trong site của phiên hiện tại. Nếu tài khoản đã xóa, chuyển site hoặc mất máy lẻ, mục đó được gỡ khỏi danh sách và bộ nhớ trình duyệt sau phản hồi hợp lệ. Khi đọc lỗi, danh sách hiện có được giữ để thử lại ở lượt sau.
- Tab Yêu thích Web xác minh các UUID nội bộ theo lô dù Dird còn trả tên và số cũ. Mục thiếu máy lẻ hoặc vắng khỏi danh bạ của site được ẩn khỏi danh sách sau phản hồi hợp lệ. Mục cá nhân vẫn lấy từ Dird. Thao tác xác minh chỉ đọc và dùng lại endpoint danh bạ đang có.

## Làm mới hồ sơ trong Lịch sử và biểu tượng điện thoại

- Khi mở Lịch sử hoặc bấm Làm mới, màn hình đọc lại hồ sơ cho các UUID đang hiển thị theo lô trong site của phiên hiện tại. UUID không còn trong danh bạ chỉ hiện máy lẻ của CDR. Kết quả xác minh thuộc màn Lịch sử và không xóa dữ liệu trong cache danh bạ dùng chung.
- Danh bạ và danh sách trạng thái trong Thống kê Admin dùng cùng biểu tượng điện thoại viền xanh dương. Admin giữ lại cờ `mobile_online` trong phản hồi Presence. Trạng thái online chưa nhận diện được điện thoại vẫn hiển thị chấm trạng thái như trước.

## Chốt và nén thống kê theo ngày

- Mốc online từ Web và tổng đài dùng chung khóa ngày Việt Nam, site và tài khoản. Cờ nguồn Web được giữ để API vẫn trả đúng các số liệu cũ.
- Backend chốt dữ liệu ngày đã qua vào `usage_daily`, một dòng mỗi site/ngày có hoạt động. Dòng này lưu tổng lượt Web, lượt đăng nhập Android và bitmap tài khoản. `usage_account_slots` giữ vị trí cố định của mỗi tài khoản giữa các ngày và site. `usage_web_visit_receipts` giữ mã lượt mở trong 7 ngày để lần gửi lại sát lúc chốt không tăng số.
- Tác vụ nền chốt theo lô trong giao dịch PostgreSQL. Nếu bước ghi tổng hợp lỗi, dữ liệu chi tiết được giữ nguyên. API đọc cả dữ liệu chi tiết và tổng hợp trong cùng một truy vấn, gộp bitmap để tính đúng số người qua nhiều ngày hoặc site. Sự kiện đến trễ được đọc ngay và cộng vào ngày tương ứng ở lượt chốt tiếp theo.
- Ngày hiện tại tiếp tục đọc dữ liệu chi tiết. Nút Làm mới đọc lại báo cáo theo ngày, còn chu kỳ trạng thái hiện tại chạy riêng như trước. Khi triển khai cần cập nhật cả cụm backend cùng đợt để tiến trình đọc thống kê đều hỗ trợ dữ liệu đã chốt.

## Tổng tài khoản hiện tại theo tenant

- Thống kê Admin xếp 8 thẻ thành hai hàng trên desktop. Thẻ **Tổng tài khoản hiện tại** đếm trực tiếp tài khoản đã tạo trong tenant V1, V3 hoặc cả hai, kể cả tài khoản chưa có máy lẻ hoặc đã bị khóa. Khoảng ngày, phân trang và bộ lọc trạng thái online/offline không ảnh hưởng đến thẻ này.
- Bảng theo ngày và nút **Sao chép bảng** giữ 7 chỉ số hoạt động theo kỳ, gồm số người đã online chung của Web và Android.

## Thống kê đăng nhập Android và người đã online

- Backend đăng ký `chatd_presence_updated` qua WebSocket tổng đài cho V1/V3 và chỉ ghi khi sự kiện có đường SIP online thuộc tenant tương ứng. Luồng chạy độc lập với Android và với trang Admin. `/api/v1/auth` ghi lượt đăng nhập ngay khi cấp phiên thành công.
- Mỗi tài khoản được xử lý tối đa một lần mỗi ngày cho mỗi site trong bộ nghe. Backend đọc một ảnh chụp SIP khi khởi động, reconnect và đến 00:00 giờ Việt Nam để tính các phiên còn online. `web_usage_events` giữ số liệu Web cũ và khử trùng theo mã tài khoản qua các nguồn cũng như các site.
- Thống kê và bảng sao chép có lượt đăng nhập Android và tổng người đã online. Sự kiện đường thoại xác nhận đường SIP đã online, nên báo cáo dùng tổng chung và giữ số Web đã có.
- Vận hành cần token dịch vụ có quyền `websocketd`, quyền nhận `events.chatd.users.<uuid>.presences.updated` cho tài khoản của site và quyền đọc trạng thái Chatd. Kết nối của bộ nghe xác minh TLS qua CA hệ thống hoặc `SMARTCALL_TLS_CA_FILE`. Kiểm tra log kết nối, rồi thử một máy Android chuyển offline → online → offline khi Admin đóng. Phiên chỉ online trong lúc backend mất kết nối có thể bị bỏ sót nếu đã offline trước lúc kết nối lại.

## Nhãn đơn vị phát triển ở thanh bên

- Khối Phát triển bởi có vạch xanh bên trái và ô SDV nằm cùng hàng với tên đội MES GROUP. Thanh điều hướng ẩn khối này khi cửa sổ rộng từ 768 px trở xuống.

## Lịch sử cuộc gọi trong 7 ngày

- Web hiển thị tối đa 50 cuộc gọi trong hôm nay và 6 ngày trước theo giờ trình duyệt. Tìm kiếm và các tab theo loại cuộc gọi áp dụng cùng phạm vi.
- `HistoryService` gửi mốc đầu ngày qua `from` khi đọc Call-Logd, đồng thời lọc lịch sử trong RAM. Màn Lịch sử bỏ ô chọn ngày và tự cập nhật phạm vi khi qua nửa đêm.

## Lọc khoảng ngày và sao chép bảng thống kê trong Admin

- Phần hoạt động dùng bộ lọc Từ ngày và Đến ngày, tính cả ngày cuối theo giờ Việt Nam. Mỗi kỳ tối đa 366 ngày. Màn hình hiển thị tổng kỳ và số liệu từng ngày khi chọn nhiều ngày. Tổng người online khử trùng theo tài khoản trong kỳ.
- Nút **Sao chép bảng** dùng dữ liệu đã tải theo site và khoảng ngày đã áp dụng. Văn bản ngăn cột bằng tab để dán vào Excel. Bảng gồm tiêu đề cột và mỗi ngày một dòng với site, ngày, lượt truy cập Web, người online trên Web trong ngày và các chỉ số cuộc gọi. Trạng thái hiện tại và danh sách tài khoản chỉ dùng trong giao diện Admin. Các ô cuộc gọi để trống khi chưa đọc được CDR.

## Thống kê V1/V3 trong Admin

- Tab Thống kê dùng chung bộ lọc Tất cả, V1, V3. Phần trạng thái hiện tại lấy danh bạ và đăng ký thoại toàn site, giữ riêng trạng thái chưa xác định, hỗ trợ lọc/phân trang và tự làm mới mỗi 15 giây khi tab đang hiển thị. API chỉ trả số liệu cho phiên Admin còn quyền.
- Lượt mở Web và người online theo ngày dùng bảng `smartcall.web_usage_events`, tạo khi backend khởi động. Mỗi tài liệu Web có một mã lượt mở để xử lý retry. Online được ghi ngay khi SIP đăng ký và tính một lần mỗi tài khoản mỗi ngày, kể cả khi tổng hợp cả hai site. Ngày tính theo giờ Việt Nam.
- Thống kê cuộc gọi đọc `public.call_logd_call_log` và bảng người tham gia qua kết nối PostgreSQL chỉ đọc. CDR gộp theo tenant và `conversation_id`, dùng ID dòng khi cuộc không có mã, và xác định nhỡ theo trạng thái riêng của người nhận. Các trường tổng đài bao gồm cả Web và Android. Lượt mở và online trong ngày hiện đo Web.

## Bố cục bàn phím và chỉ báo tải

- Ô máy lẻ chỉ giữ chữ số `0–9` khi gõ hoặc dán. Phím `*` và `#` giữ vị trí trên lưới để các nút bên dưới thẳng hàng và được khóa ở màn nhập máy lẻ.
- Thanh bên desktop hiển thị nhãn đơn vị phát triển theo ngôn ngữ, nhãn xanh `SDV` và tên đội `AI Transformation Part` màu sáng ở dòng dưới. Nội dung đội và đơn vị lấy từ cấu hình thương hiệu.
- Thẻ tra cứu máy lẻ trên bàn phím xếp tên, bộ phận và số máy thành các dòng riêng. Khu vực xem trước giữ chiều cao khi chờ tra cứu. Nút gọi nằm dưới phím `0`, nút xóa dưới phím `#`.
- Các thông báo đang tải hoặc xử lý trong Web dùng chung `LoadingIndicator`. Icon quay một vòng trong 0,75 giây ở chế độ thường và 1,5 giây khi hệ thống bật giảm chuyển động.

## Khôi phục dấu sao Gần đây sau khi tải lại trang

- Màn gọi đọc Yêu thích ngay khi mở để đồng bộ dấu sao trên tab Tất cả. Trong lúc chờ chỉ nút sao tạm khóa, còn danh sách Gần đây và gọi điện dùng bình thường. Web giữ ID gốc của mục Yêu thích để đối chiếu các phản hồi xung đột.

## Đối chiếu trạng thái Yêu thích khi tổng đài trả HTTP 409

- Khi thêm hoặc bỏ Yêu thích gặp `409`, Web đọc lại danh sách một lần bằng phiên đang thao tác và đối chiếu đúng nguồn cùng ID. Web chỉ đổi dấu sao khi lượt đọc xác nhận trạng thái mong muốn. Nếu chưa xác nhận được, Web giữ dấu sao và báo lỗi.
- Tài liệu API App có helper Java dùng chung cho hai thao tác và cách kiểm thử bằng API đọc Yêu thích hiện có.

## Tìm tiếng Việt không dấu trên Android

- `GET /api/v1/search` chuẩn hóa từ khóa, tên và bộ phận trong PostgreSQL để `dung` khớp `Dũng`. Email tiếp tục khớp chính xác toàn bộ địa chỉ hoặc phần trước `@`. Response giữ tên gốc có dấu.

## Icon chiều gọi trong lịch sử

- Lịch sử dùng icon mũi tên xanh lá cho gọi đi, mũi tên xám đậm cho gọi đến và icon điện thoại đỏ cho cuộc gọi nhỡ. Danh sách và tab lọc dùng chung các dấu hiệu; nhãn chữ và tiêu chí lọc giữ theo dữ liệu cuộc gọi.

## Trạng thái thành viên và phản hồi khi gọi nhóm

- Hộp sửa nhóm hiển thị chấm xanh hoặc xám theo trạng thái kết nối của từng thành viên đã chọn. View nạp trạng thái theo UUID sau khi đọc hồ sơ và làm mới khi WebSocket nối lại.
- Cảnh báo gọi nhóm khi không có người khả dụng dùng toast nổi như xác nhận lưu và xóa nhóm. Cảnh báo tự ẩn sau 4 giây. Lý do bỏ qua vài thành viên nằm trong hộp xác nhận gọi những người còn lại.

## Khóa bàn phím số trong cuộc gọi

- Ô nhập, phím số, nút xóa và nút gọi bị khóa khi Web đang quay số hoặc đã có cuộc gọi. Khi kết thúc, bàn phím dùng lại để nhập máy lẻ. Web bỏ luồng gửi DTMF vào phiên gọi và bỏ dãy số trên khung đàm thoại. Tiếng phản hồi lúc nhập số trước khi gọi vẫn phát cục bộ.

## Hiển thị lời mời và ghép nhánh nghe muộn trong cuộc gọi nhóm

- Checkbox trong hộp mời dùng cùng kích thước và dấu tích với bộ chọn đồng nghiệp. Màn cuộc gọi đến và màn đàm thoại đều có tối đa bốn ô trong hàng danh sách. Từ năm người trở lên, hàng hiện ba avatar và nút `+N` mở toàn bộ danh sách. Màn cuộc gọi đến hiển thị riêng avatar lớn của người gọi ở phía trên.
- Máy thành viên tra danh bạ từ lúc có lời mời để dòng Đang mời cập nhật tên và ảnh. Người đang đổ chuông chỉ được tính vào nhóm sau xác nhận ghép từ Calld.
- Host giữ yêu cầu đồng bộ đến trong lúc đang xử lý và thử lại khi Calld chưa trả đủ nhánh. Chờ tối đa 12 giây để ghép nhánh phụ đã xác nhận, sau đó thu hồi riêng nhánh chưa ghép. Cuộc đang nói chuyện và timeout 30 giây của người chưa trả lời vẫn theo từng nhánh.
- Trong lúc chờ ACK tạo phòng, host giữ lại sự kiện kết thúc kênh chính để tránh chuyển nhầm sang nhánh đang đổ chuông. Sự kiện xóa phòng kết thúc cuộc gọi khi ID khớp hội nghị hiện tại.

## Tìm nhóm đã lưu theo tên

- Tab Gọi nhóm có ô tìm kiếm cạnh nút Tạo nhóm, dùng cùng kiểu ô nhập và icon với Danh bạ. Web lọc danh sách đã tải theo một phần tên, bỏ qua chữ hoa và dấu tiếng Việt. Xóa từ khóa sẽ hiện lại toàn bộ danh sách.

## Giữ ổn định thanh lọc ngày của Lịch sử

- Nút bỏ lọc có viền và nằm trong ô chọn ngày, cạnh icon lịch. Ô đã dành sẵn chỗ cho nút này để khi chọn hoặc bỏ ngày, nhãn giữ một dòng và ô tìm kiếm không đổi chiều rộng.
- Khi vùng Lịch sử hẹp, nhóm lọc ngày chuyển xuống hàng riêng. Bỏ lọc trả focus về ô ngày để người dùng có thể chọn ngày khác bằng bàn phím.

## Đồng bộ giao diện Quản trị và Cài đặt

- Quản trị dùng kiểu tab và màu trạng thái chọn của Danh bạ, tăng tương phản badge chờ duyệt. Trên màn nhỏ, các tab xếp hai cột và nút Thêm người dùng nằm dưới nhóm chọn site.
- Khung tra cứu trong Quản trị co theo số kết quả, giới hạn vùng cuộn ở danh sách dài để giữ bộ lọc và ô tìm kiếm tại chỗ.
- Hộp Cài đặt dùng icon nét và kiểu nút của form Thêm người dùng. Trên màn nhỏ, thanh đo mic nằm trên dòng trạng thái. Hộp thoại thấp cho phép cuộn phần thiết bị và giữ các nút Đóng, Lưu trong tầm nhìn.

## Khôi phục danh sách gọi nhóm khi SIP đến trước Presence

- Máy nhận đọc Presence Chatd của đúng UUID chủ phòng khi nhận INVITE, nghe máy và kết nối lại WebSocket. Mỗi lượt đọc có tối đa một lần thử lại sau 750 ms. Kết quả REST đi qua cùng bộ kiểm tra máy lẻ, thành viên và revision với WebSocket.
- Màn đổ chuông chỉ dùng `RINGING_GROUP`. Bản tin socket mới hơn có thể thêm hoặc xóa người khỏi preview, còn GET đến muộn không được đổi lại danh sách. Các lượt đọc bị hủy khi người nhận nghe, từ chối, hết giờ hoặc kết thúc cuộc gọi.
- Host Web công bố danh sách mời của nhóm đã lưu trước cả INVITE đầu tiên. Nếu Chatd lỗi, SIP vẫn tiếp tục khi phiên và cuộc gọi còn hiệu lực.

## Đồng bộ giao diện Lịch sử cuộc gọi với Gọi điện và Danh bạ

- Lịch sử dùng cùng màu nền, kiểu chữ, tab, thanh tìm kiếm và nút làm mới với Danh bạ. Mỗi dòng ưu tiên ảnh, tên và máy lẻ, tiếp theo là chiều gọi, kết quả, thời điểm và thời lượng. Nút gọi lại dùng icon điện thoại viền như thẻ liên hệ và có nhãn truy cập.
- Màn hẹp đưa chi tiết cuộc gọi xuống dưới thông tin liên hệ và giữ nút gọi lại bên phải. Nút lọc ngày, bộ đếm tab và các trạng thái tải, trống, lỗi vẫn hiện trong cùng khung.

## Lịch sử hiển thị 50 cuộc gần nhất và dùng tên danh bạ theo UUID

- Các cuộc gọi nội bộ chỉ hiển thị tên, ảnh cá nhân và bộ phận khi khớp hồ sơ danh bạ theo UUID. Trong lúc chờ tra cứu hoặc khi tài khoản đã xóa, thẻ dùng số máy lẻ cũ. Số ngoài vẫn có thể dùng tên ghi trên CDR.
- Call-Logd được yêu cầu tối đa 50 bản ghi. HistoryService áp dụng giới hạn lần nữa sau khi ghép cuộc gọi tạm trong RAM, rồi màn Lịch sử dùng cùng tập đó để lọc theo ngày, từ khóa và tab.

## Thứ tự cập nhật lời mời khi B mời D và C còn đổ chuông

- Host chờ Chatd phản hồi bản tin có đầy đủ người đang mời trước khi quay nhánh SIP phụ, rồi kiểm tra lại thế hệ cuộc gọi. Khi Chatd từ chối hoặc hết thời gian chờ, luồng SIP vẫn có thể tiếp tục.
- Bản tin Presence đến trước SIP được áp dụng qua cùng bộ kiểm tra revision như WebSocket. Bản tin cũ đến sau không thể làm mất người vừa được thêm vào màn đổ chuông.

## Duy trì phiên Web sau khi access token đầu tiên hết hạn

- Giữ refresh token do backend cấp nếu SDK xác minh access token thành công nhưng không trả lại refresh token. Khi phục hồi phiên và tổng đài trả cặp token mới, Web đưa đúng refresh token mới cho SDK.
- Access token ban đầu vẫn có hạn được yêu cầu là 3.600 giây. Web định kỳ kiểm tra và làm mới bằng refresh token, đồng thời vẫn kết thúc phiên theo kết quả xác thực của tổng đài.

## Avatar xem trước trên màn nhận cuộc gọi nhóm

- Màn Web giữ avatar chủ phòng và đọc các avatar còn lại từ `RINGING_GROUP` của cuộc gọi đang đến. Danh sách cập nhật trong lúc đổ chuông khi host mời thêm hoặc hủy lời mời. Máy nhận loại chính mình khỏi danh sách xem trước.
- Cùng một cách hiển thị áp dụng cho lời mời từ nhóm đã lưu và cuộc gọi 1–1 được nâng thành nhóm. Dữ liệu xem trước chỉ dùng cho màn nhận cuộc gọi.

## Danh sách avatar khi gọi nhóm đã lưu

- Người bấm Gọi từ nhóm đã lưu thấy avatar các liên hệ được mời ngay lúc quay số. Viền vàng đánh dấu người đang chờ, tiêu đề chỉ đếm người đã kết nối. Avatar biến mất theo kết quả từ chối, hết giờ hoặc rời phòng.
- Avatar chờ chỉ thuộc danh sách hiển thị. Dữ liệu trao đổi với Mobile vẫn tách `GROUP` và `RINGING_GROUP`; luồng đang gọi 1–1 chỉ đổi màn sau khi Calld xác nhận ghép.

## Đồng bộ thành viên gọi nhóm giữa Web và Mobile

- `GROUP` công bố những người đang kết nối, `RINGING_GROUP` gồm cả người được mời. Khi A/B mời C/D, hai máy đang gọi vẫn hiển thị 1–1 kèm nhãn “Đang mời”. Người nhận lời mời thấy “Cuộc gọi nhóm đến”.
- Ghép thành công qua Calld mới thêm người được mời vào `GROUP`. Khi lời mời hết hạn hoặc bị từ chối, bản tin kế tiếp xóa người đó khỏi danh sách chờ. Web đọc cùng quy ước khi Mobile là host.
- Web giữ revision và cơ chế `GROUP_SYNC`, thử gửi lại một lần nếu chưa nhận ACK. Nếu Presence đến sát trước SIP, chỉ dùng bản tin đó để nhận diện lời mời của đúng người gọi.

## Tên trong thông báo gọi nhóm

- Toast rời nhóm, mời không thành công, không trả lời và báo chủ phòng ưu tiên tên từ danh bạ hoặc phiên gọi đang giữ. Khi thiếu tên, hiện máy lẻ. Thông báo đến qua Presence tra tên trên máy nhận và vẫn dùng định dạng trao đổi cũ.

## Tín hiệu âm thanh trong cuộc gọi 1–1

- Màn gọi dùng thống kê âm thanh của phiên WebRTC để làm sáng viền avatar mic đang gửi và tiếng đang nhận. Chỉ đo khi cuộc gọi 1–1 đã kết nối và người dùng đang xem màn gọi. Dừng khi tab chạy nền, rời màn, cúp máy hoặc chuyển sang hội nghị. Mic tắt thì viền của mình tắt ngay.

## Quản lý nhóm trong Danh bạ

- Gọi nhóm nằm trong Danh bạ. Đường dẫn `/call-groups` cũ chuyển đến đúng tab trong màn Gọi điện và Danh bạ.
- Tạo và sửa dùng cùng popup có form tên nhóm và bộ chọn thành viên. Xóa dùng popup xác nhận. Lưu hoặc xóa thành công đóng popup, cập nhật danh sách và phát toast. Nếu có cuộc gọi đến, popup tạm ẩn để người dùng nghe hoặc từ chối rồi có thể tiếp tục thao tác.

## Báo cuộc gọi đến và biểu tượng điều hướng

- Gỡ banner thông báo của Windows và tùy chọn bật banner trong Cài đặt. Cuộc gọi đến vẫn hiện tên người gọi, nút Nghe máy và nút Từ chối trong SmartCall.
- Ba mục Gọi điện/Danh bạ, Gọi nhóm và Lịch sử dùng chung kiểu icon nét viền. Icon theo màu chữ của mục điều hướng và sáng lên khi mục được chọn.

## Tab Sự cố quản trị

- Admin và Super Admin xem cùng danh sách sự cố theo site, thời gian, nhóm chức năng, mã lỗi hoặc mã tra cứu. Mỗi trang tải tối đa 20 dòng. Chi tiết gồm HTTP SmartCall, HTTP dịch vụ, bước xử lý và hướng dẫn theo loại lỗi.
- Backend trả `X-Request-ID` và giữ hợp đồng response hiện có. Xung đột tổng đài HTTP 400 bọc 409 được phân loại rõ trong tab Sự cố. PostgreSQL tạo `operation_incidents` khi dùng lần đầu và giữ lịch sử 30 ngày. Bảng này độc lập với khởi tạo schema bắt buộc. Nếu việc ghi bảng lỗi, log máy chủ vẫn có bản ghi cùng mã tra cứu.
- Browser chỉ gửi mã sự cố mic, loa, chứng chỉ và WebRTC được cho phép từ phiên Single ID có CSRF. Redis gộp cảnh báo cùng mã của cùng người dùng trong một phút. Tab hiển thị dữ liệu đã lọc, không lưu payload, token, cookie hoặc IP.
- Chi tiết sự cố mới hiện email từ phiên đã xác thực hoặc payload Android đã được xác minh. Với API xác thực bằng token tổng đài, hiện UUID tài khoản đã được xác minh. Hai trường nằm trong JSON của bản ghi sự cố dành cho Admin, không được ghi vào log `[INCIDENT]` của server. Bỏ qua mọi lỗi `/api/v1/avatar` khi thu thập sự cố.

## Chọn và thử loa trên Web

- Nút Thử loa định tuyến ba nốt thử vào đúng thiết bị đang chọn trong Cài đặt. Luôn có lựa chọn theo loa mặc định của hệ thống. Khi cất hộp cài đặt, dừng thẻ phát và giải phóng tài nguyên âm thử.
- Xác minh loa trước khi lưu hoặc khởi tạo kết nối thoại. Nếu loa đã lưu không dùng được, đăng ký thoại bằng loa mặc định và báo lý do. Đổi loa giữa cuộc gọi đồng bộ cả thẻ phát của SDK lẫn thẻ dự phòng.

## Báo lỗi micro khi nghe máy

- Kiểm tra micro đã chọn trước khi nhận cuộc gọi đến. Popup báo rõ khi thiếu mic, thiếu quyền hoặc thiết bị không mở được. Người dùng có thể thử lại trong thời gian đầu dây kia vẫn chờ.
- Giữ thời hạn đổ chuông khi chờ thiết bị hoặc quyền truy cập. Hủy kết quả cũ khi đổi phiên hoặc cuộc gọi đã kết thúc. Lỗi mic trả về ngay sau khi SDK dọn cuộc gọi vẫn hiện một toast.

## Đồng bộ màu khung Web và Admin

- Header Web và Admin dùng cùng màu xanh than. Sidebar dùng xanh xám đậm, tăng tương phản cho mục đang mở và thêm viền focus khi điều hướng bằng bàn phím.
- Bộ chọn ngôn ngữ dùng nút và menu tối trên header Web và Admin, mặc định sáng trên các màn còn lại. Các màu chung nằm trong `frontend/src/assets/shell-theme.css`.

## Ca vận hành — Xung đột khi cấp tài khoản tổng đài

- Ngày 11/12/2026, Web đã qua xác nhận chứng chỉ và gọi cấp phiên. Tổng đài trả HTTP 400 cho `POST /api/confd/1.1/users`, với `409 Conflict` trong nội dung. Backend trả `WAZO_REQUEST_FAILED` nên Web hiện lỗi chung. Người vận hành xác nhận tạo được tài khoản sau khi xóa Auth Identity còn sót trong **Credentials → Identities**.
- Tab Sự cố phân biệt `409` trực tiếp và `400` bọc `409`, dùng mã tra cứu chung với log backend. Hướng dẫn đối chiếu bản ghi Auth với Users trước khi dọn dữ liệu. Hợp đồng API Android giữ nguyên.

## Phân trang lịch sử quản trị

- Phê duyệt, từ chối và chuyển site thành công hiển thị toast chung tự ẩn sau 4 giây. Thông tin lỗi vẫn hiển thị tại tab tương ứng.
- Thêm hoặc xóa user, cấp hoặc thu hồi quyền Admin, phát hành hoặc xóa APK và sao chép link API dùng cùng toast thành công.
- Console chỉ tải 20 bản ghi lịch sử đã phê duyệt hoặc đã xử lý mỗi trang từ PostgreSQL. Huy hiệu hiển thị tổng bản ghi và bộ lọc site phê duyệt đưa lịch sử về trang đầu.
- Hai tab lịch sử tìm theo email, tên hoặc mã nhân viên trước khi chia trang. Áp dụng hoặc xóa từ khóa sẽ về trang đầu và giữ bộ lọc site hiện tại.

## Yêu thích khi mời thêm người vào cuộc gọi

- Hộp thoại Thêm người hiển thị Yêu thích khi ô tìm kiếm trống. Nhập từ khóa sẽ tìm trong danh bạ chung. Giữ danh sách người đã chọn khi chuyển giữa hai nguồn. Người ngoại tuyến và thành viên đang gọi tiếp tục dùng quy tắc mời hiện có.
- Hộp thoại Thêm người tìm máy lẻ từ ba chữ số tới độ dài của site. PostgreSQL và danh bạ Dird đều tìm phần số nằm trong máy lẻ, sau đó dùng máy lẻ đầy đủ khi xác nhận mời.

## Avatar thành viên trong màn đàm thoại

- Màn gọi 1–1 hiện avatar của mình và người bên kia. Màn gọi nhóm lấy danh sách đã kết nối từ snapshot và hiện tối đa bốn ô, tính cả nút `+N` khi có thêm người. Người đang được mời hiện riêng và chưa tính vào số đã kết nối.
- `CallsView` dùng danh bạ hiện có để bổ sung tên và ảnh cho thành viên mới. Part chỉ xuất hiện trong popup cuộc gọi đến, giúp nhận diện người gọi trước khi nghe máy.
- Hàng avatar và danh sách mở bằng `+N` tải ảnh gốc `org` để ảnh rõ hơn trong khung tròn.
- Hàng avatar giữ định danh theo máy lẻ khi chuyển từ gọi 1–1 sang nhóm. Thành viên đã có trượt vào vị trí mới, thành viên mới hiện dần, tôn trọng thiết lập giảm chuyển động của trình duyệt.

## Ẩn địa chỉ tổng đài khỏi popup, link chứng chỉ và log trình duyệt

- Popup cuộc gọi đến hiển thị Part từ danh bạ. Khi bộ nhớ tạm thiếu thông tin, luồng gọi bổ sung hồ sơ theo máy lẻ hoặc UUID cho đúng nhánh cuộc gọi. Nếu phần phòng ban trống, popup ẩn nhãn. Bỏ dòng hiển thị `sip:số@host` và phần tạo dữ liệu chỉ dùng cho dòng đó.
- Màn chọn khu vực và callback Single ID dùng nhãn mở trang xác nhận chứng chỉ thay cho URL in trực tiếp khi popup bị chặn. Log ứng dụng che địa chỉ và dùng tên thương hiệu hiện hành.

## Chọn lại khu vực khi phiên Web bị thu hồi

- Hộp thoại phiên bị thay thế trong `App.vue` có thêm nút **Chọn lại khu vực**. Nút này đóng cảnh báo và mở lại `SiteSelectorShell` để tải danh sách site. Phiên cũ vẫn bị thu hồi. Single ID chỉ bắt đầu khi người dùng bấm **Đăng nhập lại** hoặc tiếp tục từ màn chọn khu vực.

## Hồ sơ Single ID trên thanh quản trị

- `/api/admin/me` trả thêm tên và bộ phận lấy từ phiên Single ID trong Redis. `AdminView.vue` hiển thị avatar theo email bằng `UserAvatar`, tên và bộ phận. Phiên cũ hiện email đến khi đăng nhập lại để nhận hồ sơ mới.

## Đồng bộ bộ phận khi Android đăng nhập

- `POST /api/v1/auth` nhận `department_name` hoặc `deptName` trong payload đã mã hóa. Sau khi xác thực đúng tài khoản, backend ghi bộ phận có thay đổi vào `description`, làm mới dữ liệu danh bạ của site khi có lượt tải tiếp theo và trả bộ phận vừa lưu trong `department` và `description`. Payload bỏ trống bộ phận giữ giá trị đang lưu. Luồng Web tiếp tục dùng hồ sơ Single ID.

## Gom tên hiển thị thương hiệu về một nguồn `APP_BRAND` và cập nhật thành `SmartCall 2.0` (Đợt 11)

- **Tạo nguồn chân lý duy nhất `APP_BRAND` (`frontend/src/i18n/brand.js`, `frontend/src/i18n/index.js`, `frontend/vite.config.js`, `frontend/index.html`, `frontend/src/router/index.js`)**: Tạo [`frontend/src/i18n/brand.js`](../../frontend/src/i18n/brand.js) khai báo `APP_BRAND_NAME = 'SmartCall 2.0'` cùng `APP_BRAND` (`name`, `webTitle`, `settingsVersion`, `mark`); `withBrandParams()` trong `frontend/src/i18n/index.js` tự động chèn `{brand}`, `{webTitle}`, `{versionLabel}`, `{appMark}` vào `t()`, `localizedError()` và `translateError()`, đồng thời re-export `APP_BRAND`. Plugin `brandHtmlTitlePlugin()` trong `frontend/vite.config.js` tự động thay `<title>` của `frontend/index.html` theo `APP_BRAND.webTitle` khi dev/build, và `router/index.js` dùng `APP_BRAND.webTitle` thay chuỗi cứng `'SmartCall Web'`.
- **Chuyển toàn bộ template Vue & 3 bộ từ điển sang `APP_BRAND` (`frontend/src/App.vue`, `SiteSelectorShell.vue`, `AppHeader.vue`, `SettingsModal.vue`, `AdminView.vue`, `DownloadView.vue`, `frontend/src/locales/{vi,en,ko}.json`, `frontend/scripts/check-locales.mjs`, `frontend/tests/group-ui-preview/build.mjs`)**: Thêm nhóm key `brand` (`name`, `settingsVersion`, `webTitle`) và thay thế 43 chuỗi `"SmartCall"` thành `"{brand}"`, cùng `downloadUi.appMark` thành `"{appMark}"` trên cả 3 file `vi.json`/`en.json`/`ko.json`; gỡ miễn trừ `'SmartCall'`, `'SmartCall Web'`, `'• SmartCall Web v2.0'` khỏi `productText` trong `check-locales.mjs` để `check:i18n` tự bắt nếu còn chữ cứng thương hiệu trong template; giữ nguyên toàn bộ key kỹ thuật `smartcall_*`, `SMARTCALL_*`, cookie và đường dẫn API nội bộ.

## Tách HTTP client Wazo không xác minh TLS trong `lifespan` và đồng bộ nhãn bộ phận tiếng Việt (Đợt 10)

- **Tách riêng `wazo_client` (`verify=False`) trong [`lifespan()`](../../backend/main.py) (`backend/main.py`)**: Cập nhật `lifespan()` khởi tạo 3 `httpx.AsyncClient` độc lập gồm `client` cho `OidcClient` (giữ xác minh TLS theo `settings.tls_ca_file` / hệ thống, `timeout=15`), `wazo_client` cho `WazoClient` (`verify=False`, `timeout=15`) và `avatar_client` (`verify=avatar_verify`, `timeout=8`) để kết nối tổng đài Wazo nội bộ dùng chứng chỉ tự ký mà vẫn giữ xác minh TLS cho IdP Single ID.
- **Đổi nhãn tiếng Việt dưới sidebar (`frontend/src/locales/vi.json`)**: Đổi `navigationUi.credits` trong `vi.json` từ `"Bộ phận Chuyển đổi AI"` sang `"AI Transformation Part"` đồng bộ với bản `en.json`.

## Kéo dài thời hạn phiên `/admin` độc lập với ID token và tự chuyển SSO khi hết phiên (Đợt 9)

- **Tách TTL phiên quản trị `/admin` khỏi hạn ngắn của ID token IdP (`backend/config.py`, `backend/main.py`, `backend/.env`, `backend/.env.example`)**: Bổ sung cấu hình `admin_session_ttl` (`SMARTCALL_ADMIN_SESSION_TTL`, mặc định `43200` giây = 12 giờ, giới hạn `60..86400`) kèm validator `validate_admin_session_ttl()` trong `Settings` (chặn kiểu `bool` và fallback về `43200` khi để trống). Cập nhật `_finish_admin_sign_in()` trong `backend/main.py` sử dụng `settings.admin_session_ttl` cho cả Redis TTL, trường `expires_at` của `admin_sessions` và `Max-Age` của cookie `smartcall_admin_session` thay vì dùng `ttl` bị kẹp theo claim `exp` (~3 phút) từ `OidcClient.finish()`. Việc kiểm tra chữ ký/hạn ID token khi callback SSO và kiểm tra quyền + `grant_id` từ PostgreSQL trong `require_admin_session()` trên từng request vẫn được giữ nguyên. Đồng thời thêm `SMARTCALL_ADMIN_SESSION_TTL` đồng bộ vào `backend/.env` và `backend/.env.example`.
- **Tự chuyển hướng Single ID khi phiên quản trị hết hạn giữa lúc thao tác (`frontend/src/views/AdminView.vue`)**: Tách helper dùng chung `redirectToAdminSingleId()` với khóa một lần `redirectingToAdminSso` và dùng cho cả `initializeAdminSession()` lẫn `handleAdminUnauthorized()`. Khi request quản trị trả `401 ADMIN_SINGLE_ID_REQUIRED` (và không nằm trong callback `?error=`), giao diện giữ trạng thái chờ kiểm tra phiên và tự chuyển thẳng sang `/api/admin/sso/login` thay vì dừng lại ở thẻ đăng nhập không có nút bấm; trường hợp `ADMIN_ACCESS_DENIED` vẫn dừng ở hộp cảnh báo lỗi. Đồng thời bổ sung `isCurrentAdminSession(sessionEpoch)` vào `loadAdminContacts()` và `loadAdminDepartments()` để tránh request cũ sau đăng xuất kích hoạt chuyển hướng sai.

## Tự chọn sẵn bộ phận của người dùng khi mở tab Bộ phận (Đợt 8)

- **Gợi ý mặc định bộ phận theo hồ sơ Single ID (`frontend/src/views/CallsView.vue`, `frontend/src/components/contacts/DirectoryPanel.vue`, `frontend/src/services/auth/authService.js`, `frontend/src/state/sessionState.js`)**: `authService.synchronizeUserProfile()` lưu thêm `userSessionState.directoryDepartment` (từ `confdUser.description`), `CallsView.vue` truyền cả `:default-department` (lấy từ `userSessionState.department` hoặc fallback `localStorage.smartcall_department` đồng bộ với Header) lẫn `:fallback-department="userSessionState.directoryDepartment"` xuống `<DirectoryPanel>`. Trong `DirectoryPanel.vue`, `normalizeDepartmentKey()` chuẩn hóa dấu tiếng Việt, gộp khoảng trắng và bỏ khoảng cách quanh `(`, `)`, `/`, `-`; nếu cache danh mục bộ phận cũ chưa có bộ phận mặc định sẽ tự tải mới 1 lần (`refresh=true`), chọn sẵn dropdown và tự nạp đồng nghiệp cùng bộ phận, đồng thời giữ lựa chọn thủ công của người dùng, log kết quả ra Console F12 và bỏ qua khi ở `adminMode`.

## Bổ sung log lỗi Backend/Frontend và sửa giao diện chọn người trong `AddParticipantModal` (Đợt 7)

- **Ghi log lỗi tập trung ra terminal server (`backend/main.py`, `backend/avatar.py`, `backend/oidc.py`)**: Dùng `logging.getLogger("uvicorn.error")` tại [main.py](../../backend/main.py) kèm hàm che bí mật `_sanitize_log_token()` / `_sanitize_log_text()` để mọi handler lỗi trung tâm (`handle_http_failure()`, `hide_mobile_payload_input()`, `upstream_failure()`, `redis_failure()`, `identity_conflict()`, `storage_db_failure()`, `directory_db_failure()`), nhánh `?error=` ở `/api/auth/callback` (log rõ `idp_denied:<mã>`), lỗi máy chủ ảnh tại `avatar.py`, và lỗi metadata/JWKS/domain email ở `oidc.py` đều in ra terminal Uvicorn có status, route, mã lỗi và thông số đích an toàn.
- **Ghi log lỗi tập trung ra Console trình duyệt (`frontend/src/components/common/AppToast.vue`, API clients, Composables, Views)**: Cập nhật `AppToast.vue` tự ghi `logger.error`/`logger.warn` cho mọi thông báo lỗi/cảnh báo; bổ sung `logger.error`/`logger.warn` (tự lọc token/password/SDP qua `loggerService.js`) trong `smartCallApi.js`, `singleIdApi.js`, `adminApi.js`, `releaseService.js`, `callApi.js`, `useDirectoryResults.js`, `DirectoryPanel.vue`, `SiteSelectorShell.vue`, `SettingsModal.vue`, `CallbackView.vue`, `DownloadView.vue`, `CallGroupsView.vue`, `CallsView.vue` và `AdminView.vue`.
- **Sửa giao diện người đã chọn trong `AddParticipantModal.vue` (`frontend/src/components/call/AddParticipantModal.vue`)**: Tách vùng chip người đã chọn sang `.add-participant-selected` (flex-wrap) và gắn class `.add-selected-chip` dạng pill bo tròn đồng bộ thay cho thẻ `<button>` mặc định chưa có CSS; bổ sung `.add-participant-notice`, `.btn-add-retry` và dọn selector `.custom-check-box.*` thừa.

## Cấu hình host/port/reload Uvicorn và đồng bộ `.env` / `.env.example` (Đợt 6)

- **Đưa thông số bind Uvicorn ra biến môi trường (`backend/config.py`, `backend/main.py`)**: Thêm 3 trường `host` (`SMARTCALL_HOST`, mặc định `"127.0.0.1"`), `port` (`SMARTCALL_PORT`, mặc định `8801`, giới hạn `1..65535`) và `reload` (`SMARTCALL_RELOAD`, mặc định `true`) vào `Settings` kèm validator `validate_host()`, `validate_port()` (dùng `_reject_bool_int()`), `validate_reload()` để fallback về mặc định khi biến để trống và chặn host có khoảng trắng/ký tự điều khiển; tách hàm `run_server()` trong `backend/main.py` để khối `if __name__ == "__main__":` đọc `host`, `port`, `reload` từ `app.state.settings` thay cho giá trị cố định `"127.0.0.1"`, `8801`, `True`.
- **Đồng bộ cấu trúc `backend/.env` và `backend/.env.example` theo bản gộp deploy + mới nhất**: Chia 3 nhóm nhất quán trên cả hai file gồm (1) cấu hình deploy gốc (Web, Single ID, Redis, Wazo đơn site, `SMARTCALL_WAZO_DIRECTORY_SOURCE_UUID`, PostgreSQL, Phê duyệt), (2) các cấu hình bổ sung ở cuối (`SMARTCALL_IDP_LOG_CLAIM_SCHEMA`, `SMARTCALL_REDIS_PREFIX`, `SMARTCALL_AUTH_AES_KEY_BASE64`, `SMARTCALL_AUTH_PAYLOAD_MAX_TTL_SECONDS`, `SMARTCALL_SUPER_ADMIN_EMAILS`, `SMARTCALL_AVATAR_*`, `SMARTCALL_APK_*`, `SMARTCALL_DEFAULT_SITE`, `SMARTCALL_SITES_JSON` gồm `lancompany`/`v1`/`v3` dạng 1 dòng trong `.env` và bỏ qua bí mật trong `.env.example`), và (3) nhóm `SMARTCALL_HOST` / `SMARTCALL_PORT` / `SMARTCALL_RELOAD`.

## Sửa luồng History, chống lệch Avatar/Gọi lại và chuẩn hóa toàn bộ tên `lastname + firstname` (Đợt 5)

- **Chống mất bản ghi khi bấm Làm mới và bảo toàn danh sách khi lỗi (`frontend/src/services/data/historyService.js`, `frontend/src/views/HistoryView.vue`)**: Đánh dấu các cuộc gọi tạm vừa kết thúc trong RAM (`isLocalPending`, giữ trong 5 phút khi `forceRefresh`) để `getHistory({ forceRefresh: true })` không xóa trắng `localHistory` trước khi nhận phản hồi Call-Logd; dùng `parseRecordTimestamp()` thống nhất khi so khớp cửa sổ 2 phút và sắp xếp giảm dần; đồng bộ ngay bản ghi mới từ `smartcall-cdr-updated` trên `HistoryView`.
- **Chống lệch `peerUuid` / sai Avatar / kẹt nút Gọi lại (`frontend/src/views/HistoryView.vue`, `frontend/src/views/CallsView.vue`, `frontend/src/services/calls/callService.js`, `frontend/src/components/common/UserAvatar.vue`)**: Bổ sung `_syncActiveCallIdentity()` dùng chung cho cả `_removeDisconnectedSecondaryParticipant()` và `_promoteSecondaryLegToPrimary()` trong `callService.js` để cập nhật đồng bộ `number`, `name`, `peerUuid`, `peerEmail`, `dept` khi chuyển thành viên đại diện gọi nhóm; thêm `resolveMatchedHistoryContact()` trong `HistoryView.vue` đối chiếu `peerUuid` với số máy lẻ trên CDR để không lấy nhầm avatar/tên/bộ phận của người khác khi máy lẻ đã đổi chủ, và bỏ `expectedUuid` cũ nếu đã lệch số để `CallsView`/`CallService` tra mới chủ sở hữu hiện tại; bổ sung `callbackAt` trong query gọi lại + watcher tương ứng và toast thông báo khi đang có cuộc gọi ở `CallsView.vue`; gắn `:key="avatarUrl"` cho thẻ `<img>` trong `UserAvatar.vue`.
- **Chuẩn hóa toàn bộ nơi còn hiển thị tên ngược (`frontend/src/views/HistoryView.vue`, `frontend/src/services/calls/phoneEvents.js`, `frontend/src/components/call/ActiveCallPanel.vue`, `frontend/src/services/data/contactService.js`, `backend/directory.py`)**: Trong `HistoryView.vue`, `historyName()` ưu tiên `contact.name` đã chuẩn hóa khi khớp UUID/máy lẻ trước tên thô của CDR; `phoneEvents.js` ưu tiên tên chuẩn trong danh bạ trước SIP `displayName` khi có cuộc gọi đến; `ActiveCallPanel.vue` ưu tiên `activeCallContact.name` khi khớp `peerUuid`; `contactService.js` cập nhật `name` trong `_mergeContactFields()` và giữ tên chuẩn đã biết trong `rememberFavorite()` để tab Yêu thích Web không bị Dird ghi đè ngược; và `backend/directory.py` chuẩn hóa `contact_name()` luôn ưu tiên `lastname + firstname` (dùng chung cho cả `favorites()` và nhánh Dird).

## Chuẩn hóa tên `lastname + firstname` cho API Yêu thích (Đợt 4)

- **Sửa thứ tự tên ngược từ Wazo Dird trong `GET /api/favorite/user` và `GET /api/v1/favorite/user` (`backend/directory.py`)**: Bổ sung helper `_favorite_display_name()` ưu tiên ghép `lastname + " " + firstname` cho mục Yêu thích (fallback về `name`/`display_name`/`displayName` khi liên hệ ngoài thiếu họ tên tách rời); cập nhật `_needs_favorite_enrichment()` để vẫn tra PostgreSQL/Dird `/contacts` khi mục Yêu thích thiếu `firstname`/`lastname` dù đã có sẵn số/email/bộ phận; cập nhật `_merge_favorite_member()` và `Directory.favorites()` để dựng lại `name` bằng `_favorite_display_name()` sau khi ghép dữ liệu nguồn. Giữ nguyên `contact_name()` dùng chung và toàn bộ giao diện/logic Web hiện tại.

## Quản lý phát hành APK Android, trang công khai `/download`, bỏ DND và bỏ nút Single ID ở `/admin` (Đợt 3)

- **Bỏ nút Đăng nhập Single ID trên màn chưa đăng nhập `/admin` (`frontend/src/views/AdminView.vue`, `frontend/src/locales/{vi,en,ko}.json`)**: Gỡ bỏ nút `<button @click="startAdminSingleId">` khỏi màn `!adminUser` trong `AdminView.vue` (giữ nguyên tiêu đề, mô tả và hộp `loginError` cùng `startAdminSingleId` phục vụ luồng tự chuyển hướng khi `initializeAdminSession()` gặp `ADMIN_SINGLE_ID_REQUIRED`), đồng thời xóa key `admin.singleIdSubmit` khỏi 3 file từ điển `vi.json`, `en.json`, `ko.json`.
- **Bỏ hoàn toàn trạng thái `dnd` ("Không làm phiền") và icon `'status-busy'` (`frontend/src/components/layout/AppHeader.vue`, `frontend/src/components/common/UiIcon.vue`, `frontend/src/services/data/contactService.js`, `frontend/src/components/contacts/ContactPresenceDot.vue`, `frontend/src/components/contacts/DirectoryPanel.vue`, `frontend/src/utils/callPolicy.js`, `frontend/src/services/calls/groupCallService.js`, `frontend/src/locales/{vi,en,ko}.json`)**: Xóa `<option value="dnd">` khỏi thanh chọn trạng thái ở `AppHeader.vue` (chỉ giữ `available` và `away`); xóa `'status-busy': '🔴'` khỏi `UiIcon.vue`; bỏ `do_not_disturb` trong `hasPresenceState()`, bỏ nhánh trả `'dnd'` trong `statusOf()` và bỏ kiểm tra `contact.status === 'dnd'` trong `isContactAvailableForCall()` (`contactService.js`); bỏ `'dnd'` khỏi tập trạng thái trực tuyến trong `ContactPresenceDot.vue` và `DirectoryPanel.vue`; cập nhật chú thích bỏ DND trong `callPolicy.js` và `groupCallService.js`; xóa key `headerUi.dnd` và `logic.presence.dnd` ở cả 3 ngôn ngữ (`vi.json`, `en.json`, `ko.json`).
- **Tích hợp quản lý phát hành APK vào Backend FastAPI + PostgreSQL (`backend/config.py`, `backend/postgres_store.py`, `backend/store.py`, `backend/releases.py`, `backend/main.py`, `backend/.env.example`, `backend/.gitignore`)**: Thêm `apk_storage_dir` (`SMARTCALL_APK_STORAGE_DIR`, mặc định `backend/data/apk`) và `apk_max_size_bytes` (`SMARTCALL_APK_MAX_SIZE_BYTES`, mặc định `200 MB`) trong `backend/config.py`; thêm bảng `smartcall.app_releases` và chỉ mục `app_releases_created_at (created_at DESC, id DESC)` trong `backend/postgres_store.py`; bổ sung `list_app_releases()`, `get_app_release()`, `get_latest_app_release()`, `create_app_release()`, `delete_app_release()` trong `backend/store.py`; tạo `backend/releases.py` xử lý stream upload từng chunk qua `request.stream()` kèm băm SHA-256, dọn file tạm/APK khi lỗi hoặc ghi DB thất bại, kiểm tra chống path traversal/symlink và đóng gói payload 10 trường JSON; gắn `releases_router` (`GET /api/v1/check-update`, alias `GET /api/check-update`, `GET /api/v1/apk/{file_name}`, alias `GET /apk/{file_name}` trả `FileResponse` `application/vnd.android.package-archive`) và cụm quản trị `/api/admin/releases*` (`GET /api/admin/releases`, `POST /api/admin/releases`, `DELETE /api/admin/releases/{release_id}` dùng `require_admin_session` + CSRF) trong `backend/main.py`. Xem [Tài liệu API v1 cho Android](../TAI_LIEU_API_V1_CHO_APP.md).
- **Tích hợp quản lý phát hành APK & trang công khai `/download` trên Frontend (`frontend/src/components/common/AdminReleasesPanel.vue`, `frontend/src/views/AdminView.vue`, `frontend/src/views/DownloadView.vue`, `frontend/src/router/index.js`, `frontend/src/App.vue`, `frontend/src/services/auth/adminApi.js`, `frontend/src/services/data/releaseService.js`, `frontend/src/locales/{vi,en,ko}.json`)**: Tạo `releaseService.js` (`fetchLatestAppRelease()`, `normalizeCheckUpdatePayload()`, `formatApkFileSize()`); bổ sung `fetchAdminReleases()`, `uploadAdminRelease()` (dùng `XMLHttpRequest` stream file `.apk` nhị phân tới `/api/admin/releases?...` với `withCredentials`, `X-CSRF-Token`, `onProgress`, `AbortSignal`) và `deleteAdminRelease()` trong `adminApi.js`; tạo `AdminReleasesPanel.vue` (giao diện 2 cột upload + preview JSON `/api/v1/check-update` + bảng lịch sử 5 cột với xác nhận xóa inline) và gắn tab `#admin-tab-releases` / panel `#admin-releases-panel` trong `AdminView.vue` (kiểm tra ACK `result?.release?.id` và `result?.deleted === true`, dọn `AbortController`/timer khi unmount); thêm route công khai `/download` (`DownloadView.vue`) trước catch-all trong `router/index.js` và khai báo trong `isStandalonePage` của `App.vue` để render độc lập không gọi `restoreSession()`/`prepareUnauthenticatedLogin()`; đồng bộ `route.download`, `downloadUi.*`, `admin.releases.*` và 11 mã lỗi `errors.backend.RELEASE_*` trên `vi.json`, `en.json`, `ko.json`.

## Dọn nhánh thừa, tách hàm `provision()` / `execute_site_change()`, khôi phục hiệu ứng đổ chuông và gỡ script cũ (Đợt 2)

- **Gia cố nâng cấp quyền Admin & khóa chuyển site (`backend/postgres_store.py`, `backend/wazo.py`, `README.md`)**: Trong `_initialize_schema()`, đọc trước danh sách email có `enabled = FALSE` trước khi xóa và bỏ cột `enabled`, sau đó loại các email vừa thu hồi này khỏi `bootstrap_rows` nếu bảng cũ không còn `super_admin` nào để `.env` (`SMARTCALL_SUPER_ADMIN_EMAILS`) không cấp lại quyền cho người vừa bị thu hồi trong lượt nâng cấp; đồng thời bọc `try ... except` quanh bước lấy khóa thứ hai trong `_acquire_site_change_locks()` để `site_lock` luôn được nhả ngay cả khi `provision_lock.acquire()` ném lỗi Redis.
- **Khôi phục hiệu ứng đổ chuông danh bạ & dọn CSS (`frontend/src/components/contacts/ContactPresenceDot.vue`, `frontend/src/views/CallsView.vue`)**: Khôi phục hiệu ứng tỏa vòng sáng xanh lá (`@keyframes contact-presence-pulse-ring`, `1s infinite`) trên `.contact-presence-dot.is-ringing` khi liên hệ đang nhận cuộc gọi (thẻ Admin dùng `:connectivity-only="true"` vẫn giữ chấm tĩnh); xóa `@keyframes calls-view-spin` bị bỏ không trong `CallsView.vue`.
- **Gọn và sắp xếp theo nhóm trong `AdminView.vue` & `createServices.js` (`frontend/src/views/AdminView.vue`, `frontend/src/services/createServices.js`)**: Gỡ gán chết `eventContext.eventConnection = eventConnection`; xóa cờ không thể xảy ra `pendingDirectorySwitchWhileInactive` cùng hai nhánh kiểm tra khi tab Tìm kiếm đang ẩn (giữ `directorySwitchToken` chống race khi đổi site liên tiếp); sắp xếp lại `<script setup>` của `AdminView.vue` theo từng nhóm chức năng liền kề (Phiên & điều hướng, Cấu hình Site & helper dùng chung, Tìm kiếm & Tạo/Xóa user, Phê duyệt, Chuyển site, Quản lý tài khoản Admin); gộp vòng đời tải/gửi request dùng chung qua `runAdminListFetch()`, `runAdminItemSubmission()`, `applyUpdatedAdminItem()` và `runAdminAccountsRequest()`, đồng thời kiểm tra backend xác nhận `saved?.email` (tạo mới) và `result?.deleted === true` (xóa Admin) trước khi cập nhật danh sách hoặc hiển thị thông báo thành công.
- **Tách đường đọc danh bạ và tách nhỏ `provision()` / `execute_site_change()` (`backend/directory.py`, `backend/main.py`, `backend/wazo.py`)**: Bỏ hàm bọc `Directory._is_postgres_source()`, thay bằng `is_internal`; bỏ `_directory_contacts_response()` với hai cờ `fresh_postgres`/`web_search` để `app_users_v1` (`GET /api/v1/users`) và `directory_contacts` (`GET /api/directory/contacts`, `GET /api/user`) gọi thẳng đường đọc tương ứng rồi dùng chung `_is_matchable_directory_field_query()` (cùng `admin_directory_contacts`) và `_format_directory_contacts_result()`; tách `WazoClient.provision()` thành `_prepare_provision_target()`, `_resolve_or_gate_provision_user()`, `_link_or_create_provision_user()`, `_finalize_provision_session()` và tách `WazoClient.execute_site_change()` thành `_load_executable_site_change()`, `_resolve_site_change_endpoints()`, `_acquire_site_change_locks()`, `_preflight_mobile_site_change()`, `_deprovision_source_site_for_migration()`, `_finalize_destination_migration()` xếp liền kề cùng `_provision_destination_user_for_migration()` (dùng chung `find_provisioning_user()`), giữ nguyên khóa Redis, phục hồi `migration_partial`, kiểm tra tenant và 3 cờ chuyển đổi tài khoản cũ.
- **Gỡ script di trú SQLite và seed test cũ (`backend/config.py`, `backend/.env.example`, `backend/tests/test_postgres_store.py`)**: Xóa `backend/migrate_sqlite_to_postgres.py`, `backend/seed_wazo_test_users.py`, thuộc tính `Settings.database_path`, `# SMARTCALL_DATABASE_PATH` và lớp `SqliteToPostgresMigrationTests`; giữ nguyên 8 bảng PostgreSQL, toàn bộ `/api/v1/*`, `/api/call-groups*`, API tương thích cũ và đường Dird cho Yêu thích; cập nhật [SMARTCALL_API_POSTMAN.md](../SMARTCALL_API_POSTMAN.md) và [KE_HOACH_DANH_BA_VA_NHOM_GOI.md](KE_HOACH_DANH_BA_VA_NHOM_GOI.md).

## Dọn mã chết và cập nhật tài liệu (Đợt 1)

- **Gỡ export/redirect thừa trên Frontend**: Xóa `formatHistoryLoadError()` và method bọc `HistoryService.getRecentHistoryRange()` trong `frontend/src/services/data/historyService.js`; bỏ `export` khỏi `formatDirectoryNotice()` (`frontend/src/utils/directorySearch.js`), `failedAvatarUrls` (`frontend/src/state/avatarState.js`) và `eventConnection` (`frontend/src/services/index.js`, vẫn giữ nối vòng đời bên trong `createServices.js`); gỡ 3 redirect `/logout`, `/login`, `/messages` trùng với fallback `/:pathMatch(.*)* -> /calls` trong `frontend/src/router/index.js`.
- **Đồng bộ tài liệu vận hành & kiểm chứng**: Cập nhật [README.md](../../README.md), [SMARTCALL_API_POSTMAN.md](../SMARTCALL_API_POSTMAN.md), [HUONG_DAN_DA_SITE_V1_V3.md](../HUONG_DAN_DA_SITE_V1_V3.md) và [HUONG_DAN_FRONTEND_CHO_NGUOI_MOI.md](../HUONG_DAN_FRONTEND_CHO_NGUOI_MOI.md) bỏ hướng dẫn `SMARTCALL_DIRECTORY_SOURCE` đã gỡ, sửa mô tả `SMARTCALL_SUPER_ADMIN_EMAILS`, trạng thái PostgreSQL và hành vi `email_verified` ở `backend/oidc.py`.

## Single ID thuần cho /admin (Cách 1), Quản lý Admin và dọn dẹp PostgreSQL/Dird

- **Xác thực `/admin` hoàn toàn bằng Single ID (`backend/config.py`, `backend/postgres_store.py`, `backend/store.py`, `backend/main.py`)**: Gỡ luồng đăng nhập mật khẩu cũ (`POST /api/admin/login`, `SMARTCALL_ADMIN_LOGIN_*`, `SMARTCALL_ADMIN_SSO_ENABLED`). Mở `/admin` khi chưa có phiên sẽ tự chuyển hướng sang `/api/admin/sso/login`; callback dùng email đã được IdP ký và đối chiếu trực tiếp bảng `smartcall.admin_users` (không khóa `subject` hay đòi `email_verified: true`). Lỗi `ADMIN_ACCESS_DENIED` dừng ở thông báo từ chối truy cập mà không lặp chuyển hướng.
- **Đơn giản hóa bảng `smartcall.admin_users`, khởi tạo từ `.env` & chống sống lại cookie cũ**: Schema dùng `email`, `role`, `grant_id`, `created_by`, `created_at` (`_build_schema_statements()` tự chạy `ALTER TABLE ... DROP COLUMN IF EXISTS` cho `issuer`, `subject` và `ADD COLUMN IF NOT EXISTS grant_id`; `_initialize_schema()` kiểm tra `information_schema.columns` và xóa trước các dòng `enabled = FALSE` trước khi `DROP COLUMN IF EXISTS enabled` để không khôi phục tài khoản từng bị thu hồi ở schema cũ). `_initialize_schema()` chỉ seed `SMARTCALL_SUPER_ADMIN_EMAILS` khi bảng chưa có bất kỳ `super_admin` nào để tài khoản `.env` đã bị xóa không bị cấp lại khi khởi động lại. Mỗi lần thêm tài khoản tạo mới một `grant_id` và `require_admin_session()` đối chiếu `grant_id` giữa Redis `admin_sessions` và PostgreSQL, nên xóa rồi tạo lại ngay vẫn vô hiệu hóa cookie Redis cũ. Tab **Quản lý Admin** (chỉ hiện với `super_admin`) hỗ trợ thêm và xóa thẳng trong DB (`DELETE /api/admin/accounts/{email}`), chặn tự xóa và chặn xóa `super_admin` cuối cùng; `SMARTCALL_SUPER_ADMIN_EMAILS` và form thêm chấp nhận cả email đầy đủ lẫn phần tên trước `@` khi `SMARTCALL_ALLOWED_EMAIL_DOMAINS` có một domain.
- **Mặc định PostgreSQL cho danh bạ và dọn `.env`/fallback cũ (`backend/directory.py`, `frontend/src/services/auth/adminApi.js`, `frontend/src/services/data/contactService.js`, `frontend/src/views/AdminView.vue`)**: Gỡ `SMARTCALL_DIRECTORY_SOURCE`, `VITE_WAZO_DIRECTORY_SOURCE_UUID`, nhánh ép `use_dird` khi lọc `presence` trên Web (vẫn giữ Dird cho Favorites và `authorize_source`), gỡ fallback 404 và alias cũ trong `adminApi.js`, đồng thời củng cố CSS căn giữa `.admin-user-dialog` theo viewport. [Hướng dẫn Admin Single ID](../../README.md#single-id-cho-trang-admin-cách-1)

## Quản lý quyền Admin từ giao diện (lịch sử trước Cách 1)

`SMARTCALL_SUPER_ADMIN_EMAILS` cấp ban đầu cho email mới khi schema PostgreSQL sẵn sàng. Cổng Admin hiển thị tab quản lý khi phiên Single ID có vai trò `super_admin`. Các thao tác ghi kiểm tra CSRF và đọc lại quyền trong giao dịch khóa bảng để giữ người quản lý khi có thao tác đồng thời. (Đã thay bằng mô hình email-only + xóa trực tiếp DB ở mục trên.)

## Single ID cho Admin và bộ chọn ngôn ngữ

Admin có chế độ Single ID sau khi bật `SMARTCALL_ADMIN_SSO_ENABLED` (hiện đã chuyển thành luồng mặc định duy nhất). Callback dùng chung với luồng Web và tách giao dịch, cookie, bảng quyền với người dùng gọi. Bộ chọn ngôn ngữ dùng menu chung trên các màn Web, Admin và các bước xác thực.

## Màu trạng thái cuộc gọi trong danh bạ Web

Web hiển thị xanh dương khi liên hệ đổ chuông, đỏ khi đang gọi và xanh lá khi trở về sẵn sàng. Event Chatd chỉ có `line_state` cũng thay được trạng thái đường dây cũ. Nếu người dùng bấm gọi, `CallService` vẫn xác minh máy lẻ và đọc presence mới. Các thẻ Admin tiếp tục dùng chấm xanh hoặc xám cho trạng thái kết nối.

## Cấu hình SIP trong phiên Android

`POST /api/v1/auth` đọc thông tin xác thực SIP hiệu lực từ line chính của người dùng tại site đích sau khi xác minh token tổng đài. Response có `sip_username` và `sip_password` cho App đăng ký bằng host của phiên. Hai trường cùng là `null` nếu cấu hình thiếu hoặc không đọc được. Thiết bị xác nhận trạng thái gọi qua SIP `REGISTER`. [Hợp đồng App](../TAI_LIEU_API_PUBLIC_CHO_APP.md)

## Tìm mới danh bạ Web theo từng request

Nguồn nội bộ PostgreSQL lọc, sắp và cắt trang ngay trong SQL cho `/api/directory/contacts` khi có từ khóa hoặc bộ phận đã chọn. Truy vấn chỉ đọc hai schema trên cùng CSDL, dùng bảng `directory_employee_ids` để tìm theo mã nhân viên và loại UUID chủ token. Menu `/api/directory/departments` vẫn dùng snapshot. Hồ sơ và avatar tiếp tục dùng email phiên hoặc tra theo UUID qua `/api/directory/members`. Query dùng PostgreSQL 13 trở lên với cơ sở dữ liệu UTF-8 để chuẩn hóa tên tiếng Việt và tiếng Hàn.

## Sắp xếp route Web và Android

Các route trong `backend/main.py` được chia thành API Web, API App và phần lắp ghép FastAPI. Hàm dùng riêng được đặt cạnh nhóm gọi nó. Alias và hàm dùng chung có chú thích để lần theo một nơi triển khai. Hợp đồng OpenAPI, logic xử lý và chính sách cache không đổi. [Sơ đồ tra cứu API](ARCHITECTURE.md#đi-theo-một-api-từ-route-tới-nghiệp-vụ)

## Danh bạ PostgreSQL cho Android

`GET /api/v1/users` xác minh token và quyền đọc nguồn nội bộ, rồi đọc PostgreSQL theo tenant mỗi lượt tải. API giữ định dạng, các bộ lọc và phân trang. `GET /api/v1/search` khớp chính xác email đầy đủ hoặc phần trước `@`, giữ cách tìm một phần theo tên, máy lẻ và bộ phận. Cả hai bỏ UUID của người gọi. Web tiếp tục dùng snapshot danh bạ và tra lại máy lẻ trước khi gửi lệnh gọi. [Hợp đồng App](../TAI_LIEU_API_PUBLIC_CHO_APP.md)

## Giao diện Admin và mặc định danh bạ

Hộp thoại thêm tài khoản Admin căn giữa viewport ngay cả khi CSS toàn cục đặt lại margin. Kết quả tra cứu dùng một chấm hiện diện có nhãn hỗ trợ đọc màn hình. PostgreSQL là nguồn mặc định cho danh bạ nội bộ. Dird vẫn phục vụ xác minh quyền nguồn, mục yêu thích và các đường đọc còn phụ thuộc vào Dird.

## API Android v1 theo package

Android gửi payload AES-GCM ngắn hạn qua `POST /api/v1/auth`. PostgreSQL lưu mapping package V1/V3, Redis chặn dùng lại payload và khóa xử lý theo email. Backend cấp mới, đăng nhập hoặc dùng luồng chuyển site hiện có để cấp ở site đích. App dùng token mới cho ba API danh bạ v1. Luồng chuyển site Web vẫn qua phê duyệt Admin. Các route Android tạm thời đã được gỡ. [Hợp đồng App](../TAI_LIEU_API_PUBLIC_CHO_APP.md)

## Hộp thoại thêm người dùng và phản hồi nhóm gọi

Admin mở hộp thoại thêm người dùng với site đang tra cứu và đặt con trỏ vào email. Khi tạo thất bại, form giữ dữ liệu và hiện lỗi tại chỗ. Màn Gọi nhóm dùng toast chung cho kết quả lưu và xóa đã được backend xác nhận. Toast tự ẩn sau 4 giây mà không làm thay đổi bố cục danh sách.

## Quản lý tài khoản trong Admin

Tab Tìm kiếm cho phép tạo tài khoản theo site và xác nhận xóa ngay trên kết quả. Hai API Admin dùng phiên riêng và CSRF. Khi xóa, backend kiểm tra user và Identity đã biến mất, dọn liên kết và dữ liệu nghiệp vụ theo tenant rồi làm mới danh bạ. Lần đăng nhập Web tiếp theo cần duyệt lại nếu chế độ phê duyệt được bật. Các API App hiện tại tiếp tục dùng luồng cũ.

## Ngôn ngữ giao diện

03/12/2026. Thêm bộ từ điển Vue I18n dùng chung cho tiếng Việt, Anh và Hàn, lưu lựa chọn theo trình duyệt. Web dịch lỗi theo mã FastAPI và định dạng ngày giờ theo ngôn ngữ đã chọn. Hai bước bắt đầu và hoàn tất Single ID đưa lỗi điều hướng HTML về màn Vue, còn client API vẫn nhận JSON theo hợp đồng hiện tại. `npm run check:i18n` kiểm tra nội dung ba từ điển, cú pháp và chuỗi viết trực tiếp trong template. [Cách cập nhật bản dịch](../HUONG_DAN_FRONTEND_CHO_NGUOI_MOI.md#thêm-hoặc-sửa-chữ-hiển-thị)

## Hỗ trợ đa khu vực (V1 / V3, 5 chữ số) và chuyển site

03/12/2026. Triển khai toàn bộ kiến trúc đa site cho Web, Admin, Backend và mở rộng tối giản cho App. Chi tiết luồng, hướng dẫn `.env` và hợp đồng API xem [Hướng dẫn đa site V1 / V3](../HUONG_DAN_DA_SITE_V1_V3.md).

- **Cấu hình & PostgreSQL (`backend/config.py`, `backend/postgres_store.py`, `backend/store.py`, `backend/.env`)**: Thêm `SiteConfig` và `SMARTCALL_SITES_JSON`/`SMARTCALL_DEFAULT_SITE` (cấu hình sẵn `v1` dải `10000–30000` và `v3` dải `30001–60000`, đều `5` chữ số, kèm guard giữ tương thích ngược cho unit test truyền kwarg `wazo_*`). Bổ sung 2 bảng `user_site_assignments` và `site_change_requests` (partial unique index một yêu cầu mở mỗi `identity`) cùng `purge_tenant_user_data()` xóa dữ liệu tenant cũ trong transaction.
- **Wazo đa tenant & chuyển site (`backend/wazo.py`)**: Tham số hóa `WazoClient` theo `site`; thêm `find_email_across_sites(..., token_site=...)` tự nhận diện tài khoản ở site khác hoặc báo `409 SITE_CHANGE_REQUIRED`; bổ sung `deprovision_user_in_site()` (thu hồi phiên/token Wazo Auth + xóa user, line, SIP, extension cũ do chỉ mục toàn cục `auth_email`/`auth_user`) và `execute_site_change()` (trạng thái `migration_partial` + `pending_provision` cho phép Admin thử lại an toàn khi bước tạo mới ở site đích gặp lỗi); mở rộng `/api/register*` và `/api/v1/*` nhận `site` tùy chọn và trả metadata site.
- **Cô lập danh bạ & API (`backend/directory.py`, `backend/main.py`)**: Thêm `Directory.actor_with_site()` và tách cache (`tenant_samples`, `samples`, `presence`, `refresh_after`, `user_refresh_after`) theo `site.tenant_uuid`; bổ sung `GET /api/sites`, `POST /api/auth/site-change-request`, `GET /api/admin/sites`, `GET /api/admin/site-changes`, `POST /api/admin/site-changes/{id}/approve|reject` và gắn `site` cho `/api/auth/login`, `/api/auth/callback`, `/api/auth/user_info`, `/api/auth/wazo-session`, `/api/admin/approvals*`, `/api/admin/directory/*`, `/api/call-groups*`.
- **Web & Admin (`frontend/src/`)**: Tách composable dùng chung `useCertificateTrust.js`, thêm `SiteSelectorShell.vue` (chọn `V1`/`V3` → kiểm tra TLS → `/api/auth/login?site=...`), xử lý `SITE_CHANGE_REQUIRED` ở `CallbackView.vue` (nút vào lại site hiện tại hoặc gửi yêu cầu chuyển site), ưu tiên `smartcall_wazo_host` đã lưu trước `VITE_WAZO_HOST` khi F5 ở `authService.js`, động hóa kiểm tra 4/5 chữ số ở `directorySearch.js` và gắn badge khu vực trên `AppHeader.vue`. Nâng cấp `AdminView.vue`/`adminApi.js` thêm chọn site ở tab Tìm kiếm, nhãn/lọc site ở tab Phê duyệt và tab **Chuyển site** cạnh Phê duyệt.
- **Kiểm chứng**: Xem [VERIFICATION.md](VERIFICATION.md) (`npm --prefix frontend run check`: ESLint 0, 53 module Web, 255/255 Vitest / 29 file, build 363 module; `format:check`; `group-ui-preview/build.mjs`; 157 unittest backend OK; `pip check`; `git diff --check`).

## Đồng bộ API v1 cho Android

03/12/2026. Bổ sung sáu route Android v1, giữ các route hiện tại cho client đang dùng. Search v1 kiểm tra token và quyền nguồn nội bộ trước khi truy vấn theo tenant trong PostgreSQL. Web chuyển URL ảnh đại diện sang v1. Khi Wazo trả đủ định danh phiên mới, backend thử thu hồi phiên và refresh token cũ sau khi xác minh token thuộc đúng user. [Hợp đồng API v1](../TAI_LIEU_API_V1_CHO_APP.md)

## Nút làm mới trong Admin

03/12/2026. Bỏ nút làm mới ở thanh đầu trang. Tab Tìm kiếm dùng icon sẵn có của `DirectoryPanel`. Tab Phê duyệt dùng một icon cạnh hai tab trạng thái để tải lại danh sách và cập nhật số đếm, giữ nguyên tab đang mở.

## Dọn mã thừa và gia cố xác thực, danh bạ, lịch sử, cuộc gọi

02/12/2026. Tổng hợp đợt sửa lỗi và dọn mã thừa trên backend và frontend:

- **Xác thực Web SSO & App `/api/register*`**: Gỡ luồng `idp-logout` không dùng (`POST /api/auth/idp-logout`, `GET /api/auth/idp-logout/continue` ở `backend/main.py`; `OidcClient.logout_location()` và lưu `id_token_hint` ở `backend/oidc.py`; `Settings.idp_logout_redirect` ở `backend/config.py`), giữ `POST /api/auth/logout`. Sửa `require_session()` (`backend/main.py`) mã hóa UTF-8 cho `X-CSRF-Token` và kiểm tra `expected_csrf` rỗng để ký tự non-ASCII trả `403 CSRF_INVALID` thay vì HTTP 500. Đồng bộ `/api/register*` với `provision()` (`backend/wazo.py`, `backend/main.py`): nhận diện `userfield` có tiền tố `smartcall:register:` là tài khoản SmartCall quản lý để liên kết hai chiều với Web SSO; thêm `allow_reset` và truyền `allow_reset=False` từ `GET /api/register/check-email` để không tự reset mật khẩu Wazo khi chỉ kiểm tra; bỏ nhánh chết `WRAPPER_TENANT_FORBIDDEN`; đổi tên `wrapper_register_router` → `register_router` và `require_wrapper_key` → `require_register_key`; bổ sung `_release_lock_best_effort()` bắt `RedisError`/`LockNotOwnedError` trong `finally` của `provision()` và `register_user()`.
- **Danh bạ PostgreSQL & bảo mật cache (`backend/wazo_directory_db.py`, `backend/directory.py`, `backend/postgres_store.py`)**: Cập nhật `TENANT_DIRECTORY_SQL` và `TENANT_MEMBERS_SQL` dùng `SELECT DISTINCT ON (u.id) ... ORDER BY u.id ASC, l.id ASC, e.id ASC` cùng `_directory_row_priority()` trong `resolve_directory_rows()` để khử trùng mỗi user tối đa một dòng. Trích lớp dùng chung `_AsyncpgPoolLifecycle` cho `WazoDirectoryDB` và `PostgresAppDB`, gỡ `fetchval()` không còn nơi gọi. Trong `backend/directory.py`, bỏ cache `self.identities` 15 giây trong `actor()` để token hết hạn/thu hồi bị từ chối ngay trên `/api/call-groups*` và danh bạ (lỗi mạng/JSON trả `502`); giữ xác minh `authorize_source()` theo request nhưng bỏ gọi lặp trong `_enrich_favorites()` qua `_members_with_authorized()` và xóa cache user cũ khi `/sources` lỗi qua `_clear_user_cache()`; tách `tenant_samples` (PostgreSQL/Admin Confd) khỏi `samples` Dird theo token, cập nhật `.move_to_end()` và bảo vệ cache `("admin-presence", ...)` khi thu gọn LRU; bỏ hardcode `@samsung.com` trong `search_contacts()`, chặn truy vấn chỉ có `@domain`, và truyền `allowed_email_domains=request.app.state.settings.allowed_email_domains` từ `backend/main.py` (`admin_directory_contacts`, `directory_contacts`).
- **Làm giàu danh bạ & Lịch sử cuộc gọi**: `ContactService.hydrateContactsByUuid()` (`frontend/src/services/data/contactService.js`) và `hydrateMissingDirectoryContacts()` (`frontend/src/views/CallsView.vue`) kiểm tra `(!cached.email || !cached.dept)` để nạp bổ sung cả khi cache đã có email nhưng thiếu bộ phận, đồng thời `_mergeContactFields()` xóa cờ `departmentState === 'empty'` cũ khi bổ sung được `dept`. `historyService.js` và `HistoryView.vue` giới hạn xem/tìm/lọc CDR trong 1 tháng gần nhất (`getRecentHistoryRange()`, `isRecordWithinRange()`, `withinOneMonth: true`, tham số `from` trên `/api/call-logd/1.0/users/me/cdr`, `:min`/`:max` trên `input[type="date"]`), bổ sung `formatHistoryLoadError()` và giao diện lỗi kèm nút thử lại khi Call-logd thất bại, giữ guard `request === historyRequest` trong `finally` để tắt spinner đúng lượt mới nhất, và đổi `alert()` khi gọi lại bị chặn sang `app-toast`.
- **DND, phiên đa tab & cuộc gọi**: Bỏ chặn gọi với liên hệ DND trong `callPolicy.js`, `ContactService.isContactAvailableForCall()` và `GroupCallService`, chỉ giữ hiển thị trạng thái bận (`dnd`); `AppHeader.vue` chờ xác nhận boolean từ `authService.updatePresence()` kèm guard unmount/version request, hoàn trả lựa chọn cũ và hiện toast lỗi khi thất bại. `AuthService` dùng chung `smartcall_client_id` trong `localStorage` qua `getOrCreateBrowserClientId()` (kể cả khi refresh token) và `restoreSession()` kiểm tra `getSingleIdProfile()`, chờ `logout()`/`singleIdLogoutPromise` hoàn tất `POST /api/auth/logout` trước khi `App.vue` chuyển `/api/auth/login`. `rejectBusyIncomingCall()` (`phoneEvents.js`) gọi `sdk.Phone.reject(callSession)` trực tiếp khi thiếu `callSession.reject` thay vì `callService.rejectSdkCall()`; `IncomingCallModal.vue` và `CallService.missIncomingCall()` đưa handler lên trước `watch(..., { immediate: true })`, dọn `ringTimer`/chuông trong `onUnmounted` và chỉ phát `playCallEndedTone()` một lần sau khi xóa state cuộc gọi đến.
- **Dọn mã thừa & CSS**: Xóa `frontend/src/services/realtime/eventBus.js` (`EventHub`) cùng phần nối tại `createServices.js`, `index.js`, `wazoEventHandler.js`; xóa `frontend/src/assets/main.css` (chuyển reset `body` cho preview sang `frontend/tests/group-ui-preview/preview.css` và bỏ import ở `main.js`, `preview.js`); gỡ `getAuthenticationErrorMessage()` (`userProfile.js`), `isRegistered()`/`mute()` (`callService.js`), `callNotice` (`callState.js`, `authService.js`, `check-architecture.mjs`, `createFixture.js`), `activeCall.groupTitle` (`callService.js`, `groupCallService.js`, giữ `savedGroupName`), `window.smartcallLogger`/bộ đệm log trong `loggerService.js` (giữ no-op `clearLogs()`), `connectedAt` (`wazoEvents.js`), `getFirstAvailableRoute`/`SingleIdLoggedOut`/`meta.requiresAuth` (`router/index.js`), `noopRefreshPresence` (`AdminView.vue`), prop `adminMode` (`ContactCard.vue`), slider `ringtoneVol` (`SettingsModal.vue`), nhánh `!props.loadContacts` cũ trong `AddParticipantModal.vue` (thêm kiểm tra khả dụng theo danh sách live khi xác nhận), `animation: modal-pop` và query thừa (`name`, `dept`, `direction`) trong `App.vue`, CSS thừa trong `AppHeader.vue` và `ActiveCallPanel.vue`; gỡ SVG `forward` và 18 khóa `iconGlyphs` không dùng trong `UiIcon.vue`; sửa `@keyframes` trong `ActiveCallPanel.vue` (`calls-view-pulse-ring-amber`) và `AddParticipantModal.vue` (`calls-view-fadeInModal`, `calls-view-scaleUpModal`).
- **Kiểm chứng**: Xem kết quả chi tiết tại [VERIFICATION.md](VERIFICATION.md) (`npm --prefix frontend run check` đạt với ESLint 0, 51 module Web, 241/241 test / 29 file Vitest, build 360 module; `format:check`; `group-ui-preview/build.mjs`; 127 unittest backend OK; `pip check`; `git diff --check`).

## Chẩn đoán lỗi Single ID và tự động chuyển đổi user cũ qua SSO

01/12/2026. Callback Single ID trả `X-Request-ID` và ghi giai đoạn, loại lỗi cùng giờ UTC để phân biệt lỗi token với `state` bị ghi đè. Bỏ công cụ CLI `relink_identity.py` và gỡ luồng App OIDC PKCE (`/api/auth/app/*`, Android dùng `POST /api/register/check-email` → `POST /api/register` để tự kiểm tra/reset `401`/tạo tài khoản); thay bằng hai cờ cấu hình tự động trong luồng `provision()` cho Web SSO: `SMARTCALL_WAZO_SSO_AUTO_LINK_OLD_ISSUER` (tự nhận user cũ hoặc user tạo từ App theo email trong tenant và chuyển liên kết SQLite khi đổi issuer, vẫn chặn xung đột hai `sub` cùng một issuer) và `SMARTCALL_WAZO_SSO_RESET_PASSWORD` (tách riêng HTTP `401` khỏi `403` để chỉ tự reset mật khẩu 1 lần khi sai mật khẩu, tắt mặc định trên tenant mới). [Hướng dẫn chuyển đổi và vận hành](../../backend/doc/README.md#chuyển-đổi-tự-động-từ-idp-cũ-devidp--ssodevidp-và-sang-tenant-mới)

## URL danh bạ cho App và Postman

01/12/2026. Bổ sung `GET /api/user`, `GET /api/department`, `GET /api/department/user` và `GET /api/favorite/user` với token Wazo của người gọi. Ba route danh bạ dùng chung kiểm tra quyền và cấu hình nguồn Dird/PostgreSQL hiện có. Danh sách toàn nguồn phân trang tối đa 50 mục mỗi request. Danh sách theo bộ phận trả đủ trong một request. Yêu thích đọc từ Dird bằng token của chính chủ và chuẩn hóa về `items`. [Hướng dẫn Postman, Android Java và Web](../SMARTCALL_API_POSTMAN.md#bốn-api-danh-bạ-cho-app-và-web)

01/12/2026. Người dùng báo đã thử chạy SmartCall với nguồn PostgreSQL trong buổi sáng và các thao tác đã thử hoạt động ổn. Chưa ghi nhận chi tiết từng request hoặc số liệu tải từ lượt thử này.

## Xem ảnh đại diện lớn

30/11/2026. Bấm vào ảnh đã tải trong `UserAvatar` mở hộp thoại xem ảnh lớn. Web chỉ yêu cầu biến thể `xl` khi mở và thử `lg` rồi ảnh thu nhỏ nếu biến thể lớn không tải được. Thao tác trên avatar dừng ở nút xem ảnh để các thẻ danh bạ và hàng chọn thành viên giữ đúng trạng thái.

## Đọc danh bạ từ PostgreSQL Wazo

01/12/2026. Lookup máy lẻ giữ UUID nguồn danh bạ và ID Yêu thích đã xác minh của cùng liên hệ trong phiên. Nếu kết quả mới xác định một UUID nguồn khác, Web xác minh lại cặp nguồn và ID trước khi ghi Yêu thích.

30/11/2026. Backend hỗ trợ nguồn PostgreSQL chỉ đọc cho một UUID nguồn Dird nội bộ đã cấu hình, sau khi xác minh token, tenant và quyền đọc nguồn. Tìm kiếm và bộ phận dùng snapshot theo nguồn. Tra UUID dùng truy vấn theo lô. SQL nối trực tiếp theo quy tắc một người một máy lẻ và ghép mã nhân viên từ chỉ mục hiện có. Lọc presence tiếp tục lấy tập liên hệ từ Dird và đọc Chatd. Web để backend chọn nguồn cho tìm kiếm, bộ phận và tra UUID thông thường. Khi bấm sao trên kết quả SQL, Web tra đúng ID Dird trước khi ghi. Cấu hình mặc định là Dird. [Kế hoạch và các bước nghiệm thu](KE_HOACH_DOC_DANH_BA_POSTGRESQL_WAZO.md).

## Mã nhân viên từ Single ID

30/11/2026. SmartCall đọc claim `employeeNumber` khi đăng nhập Single ID và đăng ký vào chỉ mục danh bạ theo tenant và UUID Wazo sau khi cấp phiên Wazo. Web và Android tiếp tục dùng tên `employee_id` trên API. Tìm kiếm dùng chỉ mục SmartCall, với dữ liệu từ Single ID hoặc cột `ID` trong báo cáo import CSV đã đối chiếu. Tenant đã lưu `epId` từ bản cũ cần đăng nhập lại hoặc nạp lại mã đúng cho các UUID tương ứng.

## Tìm danh bạ bằng một ô cho Web và App

26/11/2026. Danh bạ Web và bộ chọn nhóm đã lưu gửi term chung, không dùng dropdown kiểu tìm kiếm. Khi xem một bộ phận có thể nhập từ khóa để thu hẹp. Web hiện tối đa 50 kết quả mỗi lượt tìm, ô trống ở tab Tất cả vẫn hiện liên hệ gần đây. Bộ lọc trạng thái của Yêu thích và tìm theo trường cụ thể của modal mời vào cuộc gọi vẫn dùng luồng hiện có. API chung hỗ trợ source mặc định theo quyền Dird, lọc, phân trang và trường department chuẩn hóa. Chính sách đọc Confd vẫn theo token của người dùng.


26/11/2026. Web bỏ phân trang trong các màn danh bạ và bộ chọn thành viên. Tất cả mặc định hiện liên hệ gần đây. Tìm riêng theo tên, máy lẻ, mã nhân viên hoặc email. Máy lẻ khớp toàn bộ số và mặc định cần 4 chữ số. Có thể đặt `VITE_DIRECTORY_EXTENSION_DIGITS=5` rồi build lại khi đổi dải số. Truy vấn rộng hiện tối đa 50 kết quả và yêu cầu thu hẹp. FastAPI vẫn có thể đọc từng lô từ Wazo để xây snapshot theo quyền nguồn.

Yêu thích tải một danh sách và lọc trực tuyến/ngoại tuyến tại chỗ. Mục thiếu số được ghép theo UUID hoặc ID liên hệ thuộc đúng nguồn Dird. Bộ phận chỉ hiện tùy chọn chưa khai báo khi nguồn xác nhận có bản ghi rỗng. Nếu Dird không công bố `description` và Confd từ chối đọc, danh sách bộ phận có thể còn thiếu. Tab Gọi nhóm mở các nhóm đã lưu, nút Tạo nhóm mở biểu mẫu riêng. Khi Lookup thiếu kết quả, chuẩn bị cuộc gọi tra mới nguồn danh bạ, đối chiếu toàn bộ máy lẻ, UUID đã chọn và presence trước SIP.

26/11/2026. Danh bạ phân trang dùng tenant đã xác minh của token khi đọc Dird, như luồng Web gọi trực tiếp. Nếu Confd trả 401 khi bổ sung `description`, backend kiểm tra lại token với Wazo Auth. Token còn hiệu lực và Dird đã trả dữ liệu thì vẫn hiển thị liên hệ, số máy lẻ và cảnh báo thiếu bộ phận. Token hết hiệu lực hoặc Dird từ chối đọc vẫn chặn kết quả. Lỗi API chỉ rõ bước Wazo bị lỗi.

Yêu thích đọc số nội bộ từ bảng Dird hoặc bổ sung số thiếu theo UUID qua `/api/directory/members`. Khi nguồn từ chối, liên hệ vẫn hiện trong Yêu thích với số bỏ trống. Frontend giữ mã HTTP và báo lỗi backend rõ hơn khi proxy trả body rỗng hoặc HTML. Luồng chuẩn bị gọi tiếp tục xác minh chủ máy lẻ và trạng thái trước khi gửi SIP.

26/11/2026. Bổ sung [bảng API hiện hành và cách test trên Postman](../SMARTCALL_API_POSTMAN.md). Backend có tùy chọn `SMARTCALL_IDP_LOG_CLAIM_SCHEMA` để kiểm tra tên và kiểu trường trả về khi đăng nhập Single ID. Tùy chọn mặc định tắt và không ghi giá trị token hoặc claim.

26/11/2026. Màn Gọi nhóm dùng thẻ nhóm với nút Gọi dễ nhận biết và mở bố cục riêng khi tạo hoặc sửa. Danh sách người đã chọn hiển thị avatar chữ, tên và máy lẻ bên cạnh bộ chọn danh bạ. Các biểu tượng giao diện Web dùng chung [UiIcon.vue](../../frontend/src/components/common/UiIcon.vue). Màn gọi, danh bạ, nhóm gọi, lịch sử, đăng nhập, điều hướng, cài đặt và nhật ký chọn icon bằng tên. Danh sách chọn trạng thái của trình duyệt dùng cùng bảng ký tự để giữ tùy chọn HTML chuẩn.

### Xác minh đích gọi và danh bạ theo quyền phiên

- Khi bấm gọi, tra máy lẻ từ Dird rồi kiểm tra Chatd bằng UUID hiện tại. Nếu UUID khác người đã chọn hoặc người trong lịch sử thì dừng trước SIP. Bản xem trước vẫn có thể dùng cache ngắn.
- A giữ host. Khi đích đầu không qua bước xác minh, thử đích tiếp theo hoặc hỏi gọi riêng nếu chỉ còn một người. Nếu SIP báo nhánh đầu kết thúc sớm, giữ các lời mời còn lại và chuyển sang nhánh đã mở. Lỗi SDK chưa xác định đã gửi lệnh hay chưa được báo thất bại để tránh gọi trùng.
- Modal mời đọc trạng thái của trang đang xem và khóa đích không khả dụng. Lựa chọn theo UUID tồn tại qua các trang và được kiểm tra lại khi xác nhận. Danh bạ vẫn dùng chấm xanh/xám.
- Backend cô lập dữ liệu Dird, Confd và Chatd theo token đã xác thực và nguồn. Dữ liệu bộ phận phân biệt rỗng đã xác nhận, thiếu quyền và lỗi tạm thời. Làm mới thủ công có khoảng chờ 30 giây. Lọc trạng thái đối soát khi màn đang hiện, khoảng 15 giây giữa các lượt tự tải, và lùi trang khi tổng giảm.

25/11/2026. Danh bạ, bàn phím gọi và modal mời người dùng chung chấm xanh/xám thay cho nhãn trạng thái trên từng liên hệ. Lớp nghiệp vụ vẫn phân biệt thiếu dữ liệu với ngoại tuyến khi xác minh cuộc gọi.

25/11/2026. Bàn phím gọi tra trực tiếp máy lẻ sau khi dừng gõ 300 ms và hiển thị trạng thái cho riêng UUID tìm được. Kết quả của số nhập trước không thay thế số hiện tại. Khi bấm gọi một người, CallService xác minh presence bằng lượt đọc mới trước khi gửi lệnh SIP. Nếu chưa xác minh được trạng thái thì báo người dùng thử lại.

25/11/2026. Màn Web chuyển từ chat sang Gọi nhóm cá nhân. Danh bạ dùng API lọc phía backend, 30 liên hệ mỗi trang, presence theo trang và kiểm tra lại đích khi gọi. [Hướng dẫn dùng và nghiệm thu](KE_HOACH_DANH_BA_VA_NHOM_GOI.md).

> Đây là nhật ký theo thời gian. Tên file, cấu trúc thư mục và số liệu kiểm thử trong mỗi mục thuộc mốc đó. Xem [mục lục tài liệu](../README.md) để tìm luồng hiện hành.

Ngày thực hiện: 19/11/2026. Phạm vi ghi: D:/Project/Smart_Call_Web_Refactor. Nhánh: codex/refactor-architecture. Điểm bắt đầu: fac529b; mã nghiệp vụ kế thừa affdb80. Bản gốc cùng cấp được giữ nguyên.

## 1. Chuẩn bị và kiểm tra thực tế

- Tiếp nhận yêu cầu Web, không refactor ứng dụng Android; FileQuest chỉ tham khảo.
- Trình bày sơ đồ và cây thư mục trước khi chỉnh sửa.
- Xác minh clone/main khi bắt đầu vẫn chứa mã Vue ở gốc; chưa có frontend/backend như mô tả dự kiến. Tạo bố cục theo yêu cầu mới.
- Chuyển src, public, tests, package/lock, index, Vite/jsconfig/Prettier và cấu hình môi trường vào frontend.
- Giữ Git, tài liệu, FileQuest/spec tại gốc; tạo backend/README.md mô tả phần chờ hợp đồng.
- Lưu source baseline tạm trong .refactor-tmp được ignore để đối chiếu khi tách code.

## 2. Baseline và công cụ kiểm chứng

- Baseline sau chuyển thư mục: hồi quy cũ 27/27 đạt; build thành công, 324 module, bundle đầu vào khoảng 1,19 MB.
- Bộ hồi quy cũ phụ thuộc vị trí source. Thay bằng Vitest chạy module thật và Vue component thật, không tiếp tục duy trì file kiểm thử đã trỏ vào cấu trúc bị xóa.
- Khi cài công cụ gặp lỗi npm Arborist edgesOut ở chuỗi peer devtools/Vitest; bỏ vite-plugin-vue-devtools khỏi bản refactor và dùng Vitest tương thích môi trường Node.
- Bộ mount dùng Vue createApp; không giữ @vue/test-utils sau khi xác định có thể kiểm tra trực tiếp mà không cần dependency này.
- Thêm ESLint, Prettier check, checker import/cycle/ràng buộc tầng và kiểm tra field callState cũ.
- Lần npm ci cuối ban đầu bị EPERM vì dev server đang giữ binding native Rolldown; dừng dev server trước khi cài lại.
- Cấu hình Vitest tắt transform asset URL cho public asset để component import đúng trên Windows.
- Một số test UI ban đầu lỗi do chưa đợi router và happy-dom không có confirm: đợi điều hướng trong command UI và stub confirm tại ranh giới test.

## 3. Tách kiến trúc

- Tách wazo.js khoảng 3.209 dòng thành AuthService, CallController, GroupCallController, PhoneAdapter, CallControlApi và các handler sự kiện có trách nhiệm cụ thể.
- createServices lắp ghép dependency; services.js là nơi nạp SDK thật. Service nghiệp vụ không import ngược app.
- EventConnection sở hữu socket/reconnect; handleWazoEvent xử lý nội dung nghiệp vụ; EventHub phân phối sự kiện tới các dịch vụ.
- Tách userSessionState, callState, groupCallState, recordingState; Map chứa SDK session dùng shallowReactive.
- ContactService và ChatService giữ reactive state của danh bạ/phòng. Giao diện đọc bằng computed, bỏ các bản sao mảng và listener cập nhật rỗng.
- Tách SettingsService/WazoApiClient để modal không chứa HTTP/header.
- Tách mapper hồ sơ, danh bạ hai schema, CDR; định dạng thời gian tin nhắn có file riêng.
- Tách useContactFilters, useMicrophoneMeter, useRecordingPlayer.
- Tách DialerPanel, MessageList, MessageComposer; dọn CSS trùng trong page sau khi chuyển sang component.
- Chuẩn hóa tên có nghĩa: getOrCreateDirectRoom, publishRoomsChanged, isTrustedRoomCommand, assertRoomAdmin, các hàm timeout/hủy lời mời.
- Sửa các tham chiếu myExtension/myUserUuid cũ sang userSessionState. Thêm checker để phát hiện field callState không còn tồn tại.

## 4. Lỗi phát hiện và xử lý trong lượt refactor

| Trigger / vấn đề | Thay đổi tại đúng owner | Bằng chứng |
| --- | --- | --- |
| API favorite lỗi vẫn đổi UI; bấm trùng tạo request lặp | Commit sau ACK, dùng pending map, trả lỗi HTTP | Test HTTP500/204 và thao tác đồng thời |
| Favorite phiên cũ khóa thao tác cùng contact của phiên mới | Reset pending map và metadata nguồn khi đổi phiên | Test hai request qua hai phiên |
| Xóa nhiều nhóm có lỗi nhưng báo thành công toàn bộ | Trả deletedIds/failures, giữ lựa chọn lỗi, thông báo đúng tỷ lệ | Test service và MessagesView |
| Có token bị coi là SIP online | Header đọc trạng thái registered thực | Test Header trước/sau registered |
| App yêu cầu connect lần nữa sau AuthService | Auth sở hữu kết nối login/restore; controller gộp connect đang chờ | Test SDK chỉ nhận một connect |
| Registered phát trong connect trước lúc listener được gắn | Gắn listener trước lệnh SDK | Test registered đồng bộ |
| SDK logout/disconnect hoàn tất muộn và xóa state SDK của lần kết nối mới | Chờ cleanup SDK trước login/connect tiếp theo; đối chiếu chữ ký SDK 0.49.11 | Test SDK logout/disconnect trả promise muộn |\n| Callback đã xếp hàng chạy sau logout/disconnect | Ràng buộc context và thế hệ listener | Test callback cũ không sửa phiên mới |
| SDK đăng nhập không trả kết quả làm form chờ vô hạn | Giới hạn chờ SDK auth/token 15 giây; không commit kết quả muộn | Test SDK promise treo |
| Token khôi phục bị từ chối vẫn còn coi là đăng nhập | Xóa phiên bị từ chối, chỉ khi epoch vẫn thuộc lần khôi phục đó | Test invalid restore và restore A sau B |
| Host ghi âm lấy từ fallback khác host Auth/env | RecordingService dùng host AuthService | Test URL truy vấn Calld |
| Force refresh CDR cũ về sau request mới | Dùng request generation trước commit/catch/finally | Test phản hồi đảo thứ tự |
| Khóa quay số hết sau 1,2 giây dù lookup đang chờ | Giữ lock đến khi xử lý xong; release thuộc đúng attempt | Test lookup dài, logout, kết quả SDK muộn |
| Enter trong lúc nhập IME gửi ngoài ý muốn | Composer kiểm tra isComposing | Test component thật |
| Lookup UUID không hiểu danh bạ bảng cột | Dùng chung contactMapper | Test column_types/results |
| Chọn mic thử đã lưu dù chưa bấm Lưu | Chỉ khởi động phép đo; lưu thiết bị trong handleSave | Rà luồng và test lưu cấu hình |
| Stream/mic/audio trả về sau đóng modal/chuyển lựa chọn | Generation + cleanup trong composable | Test dispose/reversed response |

Các lỗi và biện pháp của lượt audit trước vẫn được giữ: chặn response sai phiên sau đọc body; nghe máy chờ ACK; conference/recording không hồi sinh sau hủy; không thực thi command quản trị từ tin thường; không tái tạo phòng để giả cập nhật membership.

## 5. Hành vi được làm rõ

- Bỏ đăng nhập offline/token giả và cờ mockData; cấu hình cũ không bật lại được đường này.
- Không đưa lại ghim, read receipt hoặc bộ đếm chưa đọc. Giữ nội dung, thời gian và thông báo gửi thất bại.
- Ngôn ngữ khác tiếng Việt, desktop notifications, chat sound và điều chỉnh âm lượng chuông chưa có implementation đầy đủ; điều khiển hiện bị vô hiệu hóa thay vì cho thay đổi không có tác dụng.
- Backend/IdP chưa có hợp đồng: chỉ chuẩn bị ranh giới, không tạo endpoint hoặc token exchange giả.
- Đóng/thêm/xóa thành viên nhóm vẫn cần hợp đồng server và kiểm tra quyền tương ứng; giữ chặn các thao tác chưa an toàn.

## 6. Comment, định dạng và tài liệu

- Bổ sung comment tiếng Việt cho lớp, lệnh nghiệp vụ, ràng buộc phiên và cleanup.
- Phát hiện một số comment/tài liệu mới bị mất dấu do encoding pipeline PowerShell; chuyển pipeline sang UTF-8 và viết lại các đoạn bị ảnh hưởng.
- Chuẩn hóa imports và định dạng bằng Prettier; bỏ imports, hàm/listener không còn sử dụng.
- Tạo ARCHITECTURE, DEVELOPMENT_GUIDE, VERIFICATION, IMPLEMENTATION_PROMPT; cập nhật README/AGENTS/backend và bước 79 của lịch sử triển khai.
- Tài liệu cũ được giữ làm lịch sử; đường dẫn hiện hành bắt đầu từ frontend/src.

## 7. Kết quả cuối và giới hạn

- 76 kiểm thử thuộc 7 file đạt; lint và kiểm tra 50 module Web đạt.
- Build production thành công; vẫn có cảnh báo chunk đầu vào khoảng 1.197 KB, gzip khoảng 325 KB. Chưa có đo hiệu năng để khẳng định tải nhanh hơn.
- Cài đặt từ lockfile và audit dependency được xác minh; xem VERIFICATION.md để biết phạm vi.
- Mở trang login bằng trình duyệt local: hiển thị tiếng Việt, không có console error/warning ở lần kiểm tra. Không nhập credential thật.
- Không chạy SIP/media/hội nghị/ghi âm hoặc IdP trên tổng đài thật. Không triển khai production.
- Các service/page lớn vẫn còn nhiều nghiệp vụ và CSS. Việc tách tiếp cần dựa vào thay đổi cụ thể và kiểm chứng tích hợp, không chỉ số dòng.

Thông tin commit/push được báo trong kết quả bàn giao của lượt làm việc; không ghi hash tự tham chiếu vào commit này.

## 8. Audit độc lập sau refactor — 19/11/2026

- Rà lại commit a85d6dc theo yêu cầu đánh giá bảo mật, độ sạch, cấu trúc và các trường hợp chưa cover.
- Bộ chính vẫn 76/76 đạt; lint, architecture check, format và build đạt; npm audit báo 0 vulnerability tại thời điểm chạy.
- Bộ audit riêng trong cache có 11 ca: 9 không đạt, 2 đối chứng đạt, gom thành 8 nhóm vấn đề chính.
- Phát hiện: xác thực người phát group presence, SDK auth hoàn tất sau timeout, cleanup khi thu hồi phiên, accepted của sai cuộc gọi, event xóa conference không liên quan, reactivity nhãn gửi thất bại, mở lại phòng sau tombstone và vòng lặp router khi tắt hết phân hệ.
- Đo AST: ChatService 1.229 dòng; finalizeCallTermination 349 dòng; hai trang Calls/Messages vẫn hơn 800 dòng script mỗi trang. Cấu trúc feature phù hợp nhưng chưa hoàn tất làm sạch trách nhiệm.
- Ghi báo cáo và bản sao ca tái hiện: [FOLLOWUP_AUDIT_2026-11-19.md](../lich-su/refactor/FOLLOWUP_AUDIT_2026-11-19.md), [AUDIT_REPRO_CASES.md](../lich-su/refactor/AUDIT_REPRO_CASES.md).
- Không sửa mã nghiệp vụ, không gọi Wazo/IdP thật. Các phát hiện đang mở; cần sửa theo thứ tự trong báo cáo.

## 9. Rà soát file cần lưu Git — 19/11/2026

- Xác nhận node_modules ở gốc clone chỉ chứa cache công cụ; node_modules ở mọi cấp đã được loại bằng quy tắc node_modules/.
- Bổ sung .vite-temp/ và .vitest-cache/ để loại cache cả khi sinh ngoài node_modules.
- Giữ frontend/scripts, frontend/tests, eslint.config.js và vitest.config.js trong Git vì các lệnh check/lint/test cần chúng.
- Không xóa thư mục trên máy, không bỏ theo dõi source/config, không sửa mã nghiệp vụ hoặc bản gốc.
- Xác minh bằng git check-ignore và git diff --check; thay đổi ignore không cần chạy lại test ứng dụng.

## 10. Tài liệu nhập môn frontend — 19/11/2026

- Tạo doc/HUONG_DAN_FRONTEND_CHO_NGUOI_MOI.md gồm 20 chương cho người mới, giải thích khái niệm, cấu trúc, khởi động, từng tính năng và luồng từ UI tới SDK/HTTP rồi state.
- Giải thích đầy đủ 51 file source, cấu hình/test, các nhóm endpoint, response minh họa và bài thực hành lần code.
- Đối chiếu WazoApiService của Android với WazoApiClient/CallControlApi và các request còn phân tán; tách rõ code hiện tại với đề xuất chuẩn hóa API.
- Người dùng đính chính định dạng sang Markdown; bàn giao .md trực tiếp trong doc, không giữ bản Word mới tạo.
- Không sửa mã nghiệp vụ. Kiểm tra mục lục, liên kết file và độ bao phủ danh mục source; không cần chạy lại test ứng dụng cho thay đổi tài liệu.

## 11. Vá ba vấn đề ưu tiên F01 F02 F03 — 19/11/2026

- Group presence được tách vào groupPresenceSignals: xác định sender bằng UUID/danh bạ, đối chiếu peer/host/member hiện tại, yêu cầu mời chỉ từ người đã kết nối, LEFT chỉ cho chính người gửi; gộp yêu cầu lặp và giữ schema Android cũ.
- Thêm SdkAuthenticationGate dùng chung theo SDK Auth: initialize/login/validate/logout cùng hàng đợi, giữ khóa qua timeout cho đến khi SDK và cleanup kết thúc. Cleanup lỗi chặn tiếp và yêu cầu tải lại trang; request treo không cho retry chạy song song.
- Thu hồi phiên dùng logout revoked=true: invalidate scope, xóa token/profile/cache/URL media/định danh SIP cũ, dừng socket/retry/timer. Socket.close lỗi không ngăn dọn credential.
- App đóng Settings, bỏ view/cache riêng tư ngay trước khi router chuyển login và giữ modal lý do. Test UI đã bắt được trường hợp route riêng tư có thể render lại trong khoảng chờ, đã bổ sung guard.
- Thêm 27 ca hồi quy vào suite chính; tổng 103 test, 10 file. Không chỉnh sửa SDK trong node_modules, không tạo API/IdP mới.
- Cập nhật handbook, kiến trúc, báo cáo audit và kiểm chứng. F04–F08 vẫn mở ngoài phạm vi yêu cầu ba lỗi này.
- Giới hạn: chưa thử Wazo/Android thật. Contract presence cũ không có call nonce/chữ ký server; dữ liệu sender phải do server xác nhận. Bản vá client không thay ACL hoặc chứng minh chống mọi replay của cùng người dùng giữa các cuộc gọi.

## 12. Đơn giản hóa cấu trúc theo phản hồi người dùng — 20/11/2026

- Đã push bản gốc lên origin/main tại 5d5fe3e, xác nhận hash remote và working tree sạch. Sau đó chỉ sửa clone.
- Chạy baseline clone: 103 test đạt. Snapshot và mapping trước di chuyển nằm trong .refactor-tmp (Git ignore).
- Bỏ tầng app/core/features/shared, cập nhật import/test/index.html và ranh giới architecture checker. Không giữ alias shim hoặc bản sao source cũ.
- Đổi CallController/GroupCallController thành CallService/GroupCallService. Gộp state gọi/ghi âm/nhóm, ApiError và helper presence vào module sở hữu.
- Tách ActiveCallPanel, ContactsPanel, ContactCard và AddParticipantModal. View giữ lệnh/router; component giữ hiển thị/lựa chọn. Đối chiếu 282 rule CSS trước/sau, không mất rule; namespace bảo vệ các trang khác.
- Bổ sung kiểm thử UI thật và các ca F04–F08. Sửa event SIP cũ, ID hội nghị, proxy sendFailed, nhóm đóng không tự mở lại, và self-redirect. F07 vẫn cần API server để thực thi membership/ACL thật.
- Đồng bộ mật khẩu có khoảng trắng, định danh reset, dữ liệu người gọi và logger an toàn từ bản gốc.
- Viết lại cây thư mục/nhập môn/file catalog/luồng UI trong tài liệu hướng dẫn và kiến trúc. Các mục trước của nhật ký là lịch sử, không phải cây hiện hành.
- Kết quả cuối: 121/121 test (12 file), lint/architecture/build đạt. CallsView từ 3.748 xuống 923 dòng; 53 file và 14 thư mục source. Chi tiết và giới hạn nằm trong VERIFICATION.md.

- Hai lỗi UI/lifecycle phát hiện thêm: kết quả gọi cũ dừng nhầm ringback của cuộc gọi mới; danh sách đang kết nối gồm cả nhánh đã nghe. Đã sửa và có hai ca hồi quy riêng.

## 13. Gom nhóm service theo phản hồi — 20/11/2026

- Gom 19 service vào auth/calls/audio/realtime/data/common, chỉ một cấp nhóm; giữ index.js/createServices.js ở gốc.
- Source vẫn có 53 file; số thư mục con tăng từ 14 lên 20 để phục vụ phân loại có ý nghĩa. Không tái tạo các tầng app/core/features/shared.
- Có snapshot trước di chuyển; cập nhật import trực tiếp trong source và test, không để shim hoặc bản sao file cũ.
- Cập nhật cây thư mục, catalog, hướng dẫn chọn nhóm, kiến trúc và quy tắc phát triển. Bộ 121 test tiếp tục đạt sau di chuyển.

## 14. Giải thích hàm và điều kiện quan trọng — 20/11/2026

- Bổ sung 300 comment trước hàm/method/computed còn thiếu, 28 comment ở watch/lifecycle và 174 comment guard quan trọng. Nâng cấp thêm mô tả bộ lọc CDR để rõ hơn.
- Nội dung giải thích theo vai trò thực tế: View điều phối, component phát event, service sở hữu API/state/tài nguyên; không chỉ lặp tên hàm.
- Comment dài được xuống dòng để đọc trong editor; dùng JSDoc cho hàm và // cho nhánh xử lý.
- Bổ sung chương 21 của handbook để giải thích cách đọc guard về phiên, SIP ID, quyền và HTTP.
- Đã chốt: 461/461 hàm có tên/method/getter/computed có giải thích; đối chiếu AST của 52 module không đổi logic, template/style không đổi. 121 test, lint, architecture, build và format:check đều đạt.

## 15. Đồng bộ lỗi vừa sửa ở bản gốc — 20/11/2026

- Đối chiếu ff191f4, 86b2011 và 7485481; chuyển logic theo dependency hiện có, không copy wazo.js hoặc đổi cấu trúc thư mục.
- Giữ A là host khi B yêu cầu thêm C; tách call_ended khỏi rời hội nghị; giữ queue kết thúc nhánh lúc REST ghép còn chờ và dọn theo thế hệ.
- Gắn lại listener sau SDK connect/unbind; kiểm chứng bằng emitter/_transferEvents thật của SDK đã cài.
- Phím số cập nhật trước tiếng phím, không mở AudioContext; badge menu/từng phòng dùng cùng state, lưu metadata tạm theo host/UUID và khôi phục ngoài trang chat.
- Cập nhật AGENTS/architecture checker đúng yêu cầu mới, giữ cấm pin/read receipt. Comment và handbook được cập nhật cùng hành vi.
- 143/143 test (14 file), lint, architecture và build đạt. Thêm 22 ca; source vẫn 53 file/20 thư mục. Chưa thử tổng đài/Android thật.
- Chi tiết, đường đọc code và checklist: [bản sửa mới](LATEST_FIXES_2026-11-20.md).


## Đồng bộ bổ sung hiển thị nhóm Web — 20/11/2026

Đã chuyển tiếp bản main d0dc85d vào refactor theo yêu cầu mới: tách groupConnectedExtensions/groupPendingExtensions, snapshot GROUP_STATE có revision, GROUP_SYNC khi incoming/accepted/reconnect. ActiveCallPanel chỉ đếm người đã kết nối, bỏ tiêu đề số cũ. Giữ ánh xạ ID B/C sau merge và dọn lời mời khi SDK lỗi/null/timeout. EventConnection báo mở socket qua callback được lắp tại createServices, không import ngược nghiệp vụ.

Kết quả hiện hành: 148/148 test (14 file), lint/architecture/build đạt; các số 143 ở mục trước là mốc trước bổ sung này. Đã gồm toàn bộ bản sửa trước về host, listener SDK, tiếng phím và badge lưu tạm. Chưa thử tổng đài thật; cả ba máy Web cần cập nhật cùng bản.


## Gọi từ hội thoại — 20/11/2026

MessagesView.startVoiceCall chỉ phát app-action/dial cho chat 1-1. App.onDial là nơi duy nhất chuyển route kèm number/autocall; CallsView nhận query và gọi CallService.startCall. Không gọi router.push('/calls') thêm lần nữa vì sẽ làm mất query tự gọi.

Chat nhóm: MessagesView lấy máy lẻ thành viên, bỏ chính mình/trùng số → GroupCallService.startGroupCall → ContactService.isContactAvailableForCall loại bận/đổ chuông/DND/offline/không xác định khả dụng → không còn ai: dừng; còn một: CallService.startCall; nhiều người: khởi tạo nhóm và mời các nhánh còn lại. Phần kiểm tra SIP, mic và phiên vẫn thuộc dịch vụ gọi. Người gọi ban đầu giữ host.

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

Xem [hướng dẫn vận hành backend](../../backend/doc/README.md) để tra cách chạy, cấu hình và API.


## Nhập cấu hình từ bản mẫu — 20/11/2026

Đặt bản dán gốc tại backend/doc/backendV1.py trên máy cần chạy, sau đó từ thư mục gốc gọi:

~~~powershell
.\backend\.venv\Scripts\python.exe -X utf8 backend/import_reference_env.py
~~~

Script đọc các dòng môi trường, không thực thi code tham chiếu. Nó điền issuer/client ID/client secret, Redis URL/TTL, PUBLIC_ORIGIN từ callback mẫu, discovery và JWKS đặc thù /t/display.company/oauth2/jwks. Chạy lại sẽ đồng bộ lại các giá trị IdP/Redis từ mẫu; giữ nguyên Wazo/CA đã cấu hình. Không sao chép credential MinIO/LLM/RDP/database vì SmartCall không sử dụng chúng. Secret chỉ ghi vào backend/.env bị ignore; Git chỉ chứa script và test. Sau pull ở máy khác phải chạy script tại máy đó với bản mẫu cục bộ hoặc tự điền .env; Git không chuyển secret.

Trong mẫu chưa có WAZO_ADMIN_USERNAME, WAZO_ADMIN_PASSWORD và WAZO_TENANT_UUID: cần quản trị cung cấp ba giá trị này. TLS_CA_FILE chưa có file CA để điền; chỉ cần khi Python chưa tin CA máy chủ. Context internal, template global/webrtc và dải 1000–9999 là mặc định thử nghiệm theo yêu cầu, chưa được xác nhận trên server. Redis TTL lấy từ mẫu nhưng thời hạn phiên thực tế vẫn bị giới hạn bởi exp của ID token.

Kiểm chứng cập nhật: 16 test backend đạt, gồm mapping env, giữ Wazo/CA, chạy lại không trùng biến và từ chối callback mẫu bất thường. Chưa gọi IdP/Redis/Wazo thật.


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

Công cụ backend/manage_identity_db.py hỗ trợ list/add/delete, đọc đúng Settings.database_path, lọc tenant/username, hiển thị issuer/sub riêng; INSERT không ghi đè và DELETE có tenant+UUID. Tự backup bằng SQLite API trước ghi. Công cụ chỉ chỉnh DB, không gọi API Wazo/IdP/Redis; cần dừng backend khi sửa để test. Xem [hướng dẫn quản lý SQLite](../../backend/doc/README.md#7-quản-lý-cấu-hình-và-liên-kết-sqlite).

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

## Xử lý lời tổng đài khi từ chối cuộc gọi — 23/11/2026

- Gọi 1-1 giữ nguyên đường phát lời từ chối từ Wazo. Ở phía gọi, nút **Thêm người** và lệnh mời chờ Calld xác nhận bridge với đúng người đối thoại trên đúng SIP Call-ID. Web nhận máy có thể bật nút sau ACK nhận cuộc gọi.
- Host gọi nhóm tắt audio riêng của từng nhánh mời từ lúc SDK tạo thẻ audio. Host chỉ mở một đường nghe đã xác nhận. Nhánh chưa có đối tác giữ trạng thái đang mời, không được ghép hoặc tính vào số người kết nối. Các thành viên tiếp theo được tính sau khi API hội nghị trả thành công. A tiếp tục là host.
- Đã kiểm thử frontend bằng SDK và API mô phỏng cho gọi 1-1, gọi B và C ngay từ đầu, mời C khi đang nói với B, ghép thành công và cuộc gọi kết thúc trong lúc chờ API. Chưa kiểm tra âm thanh trên tổng đài thật. Nếu Wazo trộn thông báo của C vào luồng A–B từ phía máy chủ, Web không thể tách lời đó khỏi luồng thoại.

## Wrapper thử nghiệm đọc context Wazo

26/11/2026. Bổ sung GET /api/wrapper/contexts cho Web, App và Postman trong môi trường thử. Bật bằng biến SMARTCALL_WAZO_WRAPPER_TEST_KEY và gửi X-SmartCall-Test-Key. Backend dùng credential Wazo đã cấu hình, chỉ đọc một trang context trong tenant cố định và lọc trường trả về. 56 ca unittest backend đạt, một ca bỏ qua. Đã kiểm tra route tắt, key sai, key đúng, giới hạn truy vấn và thu hồi token trên Wazo mô phỏng.

26/11/2026. Thêm POST /api/wrapper với JSON method, path, query và header X-SmartCall-Test-Key cho Android và Postman. Danh sách thao tác hiện gồm GET /api/confd/1.1/contexts với limit/offset. Kiểm thử backend đạt 57 ca, một ca bỏ qua. Lệnh, query và Origin không hợp lệ bị chặn trước Wazo. GET /api/wrapper/contexts tiếp tục phục vụ phép thử cũ.

26/11/2026. Mở rộng POST /api/wrapper hỗ trợ GET/POST/PUT/DELETE/PATCH tới các tiền tố Wazo cho phép (/api/confd/1.1/, /api/dird/0.1/, /api/chatd/1.0/, /api/calld/1.0/, /api/call-logd/1.0/) bằng admin token trên tenant cấu hình; chặn cứng /api/auth/*, thông số/mật khẩu SIP, xóa user/context/extension, sửa auth/password/userfield, path traversal (kể cả mã hóa kép) và lọc bỏ trường nhạy cảm khỏi response. Bổ sung POST /api/register nhận firstname, lastname, username, email, department (cùng X-SmartCall-Test-Key) để kiểm tra trùng email/username -> tạo user + gán máy lẻ + ghi description -> đăng nhập trả token/refresh_token cho App/Web/Postman. Cập nhật hướng dẫn tại README.md và doc/SMARTCALL_API_POSTMAN.md.

26/11/2026. Bổ sung bộ Postman Collection ([SmartCall_Open_Endpoints.postman_collection.json](../postman/SmartCall_Open_Endpoints.postman_collection.json)) và Environment mẫu ([SmartCall_Local.postman_environment.json](../postman/SmartCall_Local.postman_environment.json)) bao phủ toàn bộ các cổng đang mở (8801 backend / 8800 Vite proxy), /api/wrapper/contexts, /api/register, cả 5 nhóm dịch vụ Wazo trong POST /api/wrapper và /api/directory/*, /api/call-groups kèm bảng hướng dẫn nguồn lấy từng tham số tại doc/SMARTCALL_API_POSTMAN.md.

26/11/2026. Bổ sung GET/POST /api/register/check-email (trả {exists: false, user: null} hoặc {exists: true, user: {...}} không chứa auth/password/userfield) và nâng cấp POST /api/register thành tìm-hoặc-tạo theo email: nếu chưa có email thì tạo user mới + cấp máy lẻ + ghi description + trả token (tự lấy local-part nếu thiếu username); nếu email đã có thì trả 200 kèm thông tin user hiện có (và token mới nếu tài khoản thuộc SmartCall quản lý, có password đúng hoặc bật opt-in). Cập nhật bộ test backend, Postman Collection và tài liệu.

26/11/2026. Cập nhật /api/register/check-email (GET & POST) trả kèm token và refresh_token khi email đã tồn tại trên Wazo (dùng helper xác thực chung với POST /api/register, không đổi mật khẩu tài khoản cũ). Nâng cấp Directory.describe (backend/directory.py): giữ nguyên quyền đọc nguồn Dird theo token người dùng nhưng khi bổ sung trường description từ Confd sẽ dùng admin token của backend (nếu đã cấu hình credential quản trị) để user thường vẫn hiển thị đầy đủ bộ phận của đồng nghiệp; đồng thời cập nhật đồng bộ department trong tab Yêu thích và màn hình Lịch sử cuộc gọi.

26/11/2026. Theo xác nhận kiến trúc đăng nhập tập trung qua Single ID / Mobile Launcher (không dùng form đăng nhập mật khẩu trên app/web), cập nhật _resolve_existing_user_session tại backend/wazo.py dùng chung cho /api/register/check-email và /api/register: khi tài khoản cũ đã tồn tại nhưng mật khẩu khác SMARTCALL_WAZO_DEFAULT_PASSWORD (401/403 WAZO_CREDENTIALS_REQUIRED), backend dùng admin token gọi POST /api/auth/0.1/users/password/reset?user_uuid=... đồng bộ về mật khẩu hiệu lực rồi đăng nhập lại để trả token và refresh_token ngay cho App/Postman. Giữ nguyên hành vi chặn reset của luồng SSO provision() và không cấp token khi tài khoản bị khóa (enabled=false).

29/11/2026. Dùng chung biểu tượng làm mới mũi tên tròn nét mảnh trên nút riêng cạnh ô tìm kiếm của Tất cả, Yêu thích và cạnh ô chọn Bộ phận. Bộ lọc Yêu thích hiển thị chấm trắng cho tất cả, xanh cho trực tuyến và xám cho ngoại tuyến.
