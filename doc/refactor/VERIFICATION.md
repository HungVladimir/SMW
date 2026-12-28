# Kiểm chứng bản refactor dễ đọc

## Kiểm chứng `Số người sử dụng` từ CDR Wazo

- Chạy trực tiếp SQL `call_active_user_statistics()` trên PostgreSQL WASM (PGlite): cuộc nhóm (A gọi B/C nghe, D nhỡ, E từ chối → chỉ A, B, C), A gọi rồi tự hủy (tính A, bỏ D), cuộc bị chặn (bỏ qua), `user_uuid` rỗng (bỏ qua), ca đêm 01:00 gọi nhỡ người ca ngày (chỉ tính người gọi ca đêm), hôm sau D gọi lại nhưng không ai nghe (tính D), ranh giới `00:00` UTC→VN, tách `tenant_uuid` giữa V1/V3 (`daily=[3, 2, 3]`, tổng kỳ V1 = `6` thay vì `8`, V1+V3 = `7`), và khoảng rỗng (`{None: 0}`).
- Đối chiếu chỉ đọc trên DB công ty (`17/12 → 28/12`): `TONG_KY = 990` người sử dụng duy nhất, `calls_missing_source_uuid = 112` / `20.818` cuộc (~`0,54%`).
- Cập nhật `test_admin_call_talk.py` (tổng kỳ `None`, khoảng rỗng `0`, cô lập lỗi khi `call_active_user_statistics` hoặc `call_statistics` lỗi) và `admin-approval.test.js` (nhãn `Số người sử dụng`, thẻ tổng `5` không cộng dồn `4 + 3`, tiêu đề cột sao chép Excel).
- Đạt **211/211 ca backend** (`pip check` sạch) và **367/367 ca frontend / 33 file** (lint, kiến trúc 75 module, 812 key `vi`/`en`/`ko`, Prettier, bản dựng Vite 418 module). Chưa commit/push.

## Kiểm chứng tổng thời gian đàm thoại theo ngày (lưới 3×3)

- Chạy trực tiếp SQL `call_talk_statistics` và `call_statistics` trên PostgreSQL WASM (PGlite) qua 7 nhóm tình huống: cuộc 1–1 loại bỏ thời gian đổ chuông / không nghe / 0 giây / cuộc bị chặn; cuộc gọi nhóm chồng lấn (trùng lặp, cùng giờ bắt đầu, lồng nhau, có khoảng nghỉ, đồng thời khác `conversation_id`, trùng `conversation_id` khác tenant); cuộc qua 00:00 Việt Nam, kết thúc đúng 00:00:00, kéo dài 3 ngày, nhập giờ UTC, cắt biên kỳ và truy vấn riêng ngày sau khi không có cuộc mới; dữ liệu lỗi (`date_end IS NULL`, `date_end < date_answer`, `conversation_id` rỗng/`NULL`, qua nửa đêm thiếu `conversation_id`, hội thoại lẫn nhánh hợp lệ và nhánh lỗi); **1.500 cuộc × 0,4 giây** trả chính xác `600` giây (`int`) trong ~13,4 ms; làm tròn tổng ngày (`10,6`s → `11`s); **1.500 dòng CDR hỗn hợp** (1.200 cuộc 1–1 + 100 nhóm × 3 nhánh chồng lấn) trả chính xác `90000` giây (`25:00:00`) trong ~11,9 ms trên PGlite.
- Kiểm tra unit test backend `test_admin_call_talk.py`: ranh giới ngày Việt Nam, phân biệt ngày trống `0` và ngày thiếu dữ liệu `null`, cô lập lỗi khi `call_talk_statistics` hoặc `call_statistics` thất bại, cuộc xuyên đêm ở ngày không có cuộc mới, ép kiểu `int` và log cảnh báo không chứa PII.
- Kiểm tra frontend `admin-approval.test.js`: 9 thẻ thống kê (`3×3` desktop, `2` cột màn nhỏ), hiển thị `41:05:05`, giữ số giây nguyên khi sao chép Excel, cảnh báo khi thiếu dữ liệu tổng đài, và định dạng an toàn với `0`, `3599.6`, `360000`, `null`, `undefined`, chuỗi rỗng, số âm, `NaN`/`Infinity`.
- Đạt **209/209 ca backend** (`pip check` sạch) và **367/367 ca frontend / 33 file** (lint, kiến trúc 75 module, 812 key `vi`/`en`/`ko`, Prettier, bản dựng Vite 418 module). Đã đối chiếu chỉ đọc cấu trúc & số liệu CDR công ty (`0` lỗi `date_end`, `0` thiếu `conversation_id`, `1.104/1.104` ngày 27/12; `0/61` bridge `softmix` có ≥ 2 `linkedid`; 2 cặp mẫu `simple_bridge` 2 `linkedid` chỉ sinh 1 CDR; 30 ngày có `0` cặp cùng `conversation_id` và `19` cặp `simple_bridge` song song khác `conversation_id`). Chưa đo `EXPLAIN ANALYZE` cho khoảng 366 ngày trên DB công ty.

## Kiểm chứng phê duyệt Web qua đăng nhập Android

- Mô phỏng Web gửi hồ sơ V1 rồi Android cấp tài khoản và đăng nhập thành công. Xác nhận hồ sơ có thời điểm duyệt và người duyệt `smartcall-android`. Khi chuyển sang V3, hồ sơ V1 được dọn và yêu cầu chuyển vẫn hoàn tất theo luồng hiện có.
- Xác nhận lỗi cấp phiên Android không duyệt hồ sơ. Mô phỏng lỗi PostgreSQL chỉ ở bước ghi trạng thái, sau đó kiểm tra Web lấy đúng UUID Wazo V1 dù hồ sơ còn chờ. Lần đăng nhập Android tiếp theo cập nhật hồ sơ V1, giữ hồ sơ chờ ở V3 và giữ người duyệt nếu hồ sơ V1 đã được duyệt.
- Đạt 203 ca backend, `pip check` và `git diff --check`. Các ca dùng Wazo và PostgreSQL mô phỏng.

## Kiểm chứng làm mới Admin và lịch sử từ chối

- Mô phỏng Web gửi hồ sơ phê duyệt ở V1, Android đăng nhập V1, Web gửi yêu cầu chuyển V3 và Android hoàn tất. Xác nhận hồ sơ V1 rời hàng chờ, yêu cầu Web chuyển sang Đã xử lý với người xử lý `smartcall-android` và Web đăng nhập lại bằng UUID V3.
- Kiểm tra từ chối chỉ tác động hồ sơ còn chờ, lưu người xử lý và thời điểm. Tra lại bản ghi đã từ chối theo site và mã nhân viên sau khi cùng email gửi yêu cầu mới. Khi luồng chuyển site đang giữ khóa danh tính, thao tác từ chối trả `409 SITE_CHANGE_BUSY` và giữ yêu cầu.
- Dùng đồng hồ giả lập trong Admin thật để giữ tab mở 60 giây và mô phỏng người dùng quay lại tab trình duyệt. Xác nhận không phát sinh request cho hai hàng chờ. Khi bấm tab hoặc nút Làm mới, chỉ danh sách tương ứng được đọc lại. Kiểm tra hồ sơ chuyển vào Đã xử lý và bộ lọc site trong Đã từ chối.
- Đạt 202 ca backend, 366 ca frontend, lint, kiểm tra kiến trúc, từ điển, định dạng, bản dựng Vite và `pip check`. Các ca chuyển site dùng Wazo và PostgreSQL mô phỏng.

## Kiểm chứng thử lại khóa cấp phát thống nhất 15 giây

- Mô phỏng hai tài khoản Android cấp mới trên cùng site và luồng Web `provision()` gặp khóa bận một lần. Cả hai chờ khóa nhả rồi hoàn tất cấp phát an toàn, không còn khóa treo.
- Khi khóa bận xuyên suốt, xác nhận 12 lượt lấy khóa, 11 khoảng chờ có tổng 15 giây, phản hồi `409 WAZO_PROVISION_BUSY` và không gửi yêu cầu tạo user lên Wazo. Hủy chuyển site đang chờ kho số nhả khóa danh tính và giữ khóa của tác vụ đang cấp phát. Chuyển site Admin gặp khóa bận cũng nhả khóa danh tính.
- Mô phỏng chuyển V1 sang V3 trong lúc Web chờ kho số V1. Web trả `SITE_CHANGE_REQUIRED`, phân bổ vẫn là V3 và chỉ còn tài khoản V3. Nếu luồng chuyển site đang giữ khóa danh tính, Web trả `SITE_CHANGE_BUSY` và nhả khóa kho số.
- Đạt **202/202 ca backend** và `pip check`. Các ca dùng dịch vụ mô phỏng. Thời gian phản hồi qua proxy, Android và Wazo công ty cần được đo tại môi trường triển khai.

## Kiểm chứng ô tìm kiếm và nút X trong Admin

- Kiểm tra tra cứu người dùng, lịch sử Phê duyệt, lịch sử Chuyển site và Sự cố bằng component thật. Gõ liên tiếp chỉ gửi từ khóa cuối sau 300 ms, bắt đầu ở trang đầu. Bấm X xóa từ khóa và đưa focus về ô nhập.
- Kiểm tra Sự cố tự tìm theo bộ lọc đã áp dụng. Bấm Lọc áp dụng lựa chọn mới, sau đó xóa từ khóa vẫn giữ site vừa chọn.
- Mở bản xem trước trình duyệt để kiểm tra icon đỏ nằm trong ô Danh bạ và lịch sử Admin. Đạt 365 ca frontend, lint, kiểm tra kiến trúc, từ điển và build Vite.

## Kiểm chứng vòng tải Admin và bộ lọc Lịch sử

- Edge giữ phản hồi trạng thái Admin để kiểm tra vòng xoay 15 px nằm giữa nút, thay đổi góc xoay trong lúc chờ và được thay bằng icon Làm mới khi có kết quả.
- CDR mẫu gồm gọi đi thành công, gọi đi bị từ chối, gọi đến đã nghe và gọi nhỡ. Ca kiểm thử xác nhận số hàng, số trên cả bốn tab, icon, kết quả sau khi tìm kiếm và bộ lọc đọc từ RAM.
- 365 ca frontend, lint, kiến trúc, từ điển, định dạng và bản dựng đạt.

## Kiểm chứng Làm mới trạng thái trong Admin

- Kiểm thử mở Thống kê, chờ 60 giây, chuyển trạng thái hiển thị của tab trình duyệt, bấm Làm mới thống kê và đổi site. Các thao tác này không gọi API trạng thái. Bấm nút riêng gửi đúng site và hiển thị số mới.
- Hai lượt đọc Admin liên tiếp nhận hai trạng thái Chatd khác nhau trong khoảng từng dùng cache. 196 ca backend và 365 ca frontend đạt. Lint, kiến trúc, từ điển, định dạng và bản dựng Vite đạt.

## Kiểm chứng tab Lịch sử trong màn gọi

- Kiểm thử mở tab thứ năm mới tải CDR, giữ bộ lọc khi quay lại, dừng lắng nghe CDR khi rời tab và ngăn Gọi lại lúc đang bận. Liên kết `/history` vẫn đến đúng tab. Kiểm thử lịch sử tiếp tục xác nhận giới hạn 7 ngày, xử lý lỗi tải và đối chiếu UUID.
- Edge dùng dữ liệu mô phỏng tại 1440, 1280 và 390 px. Năm tab vừa khung ở cả VI, EN và KO. Danh sách lịch sử tự cuộn, các khung giữ nguyên chiều cao khi đổi tab, bộ lọc Gọi nhỡ và Gọi lại hoạt động.
- 365 ca frontend, lint, kiểm tra kiến trúc, từ điển, định dạng và build đạt.

## Kiểm chứng thống kê cuộc gọi, banner, tổng trạng thái và danh bạ bộ phận

- Worker và banner trực tiếp chỉ đóng khi bấm. Các ca kiểm thử xác nhận không focus, không gọi mở tab, vẫn đóng được banner và không phát trùng khi SDK gửi lại cùng SIP ID. Edge headless gửi và đóng được banner bằng worker mới.
- Thống kê chỉ trả các số tổng theo site và thời điểm đọc. Ca kiểm thử phân biệt ngoại tuyến với thiếu trạng thái và kiểm tra API không cần tham số lọc người hoặc phân trang. Bảng theo ngày và bảng sao chép tiếp tục có số liệu tài khoản.
- Kiểm tra truy vấn CDR bằng PostgreSQL/PGlite. Sáu kết quả đối chiếu bao gồm nhóm 5 người nghe và 5 người nhỡ, thiếu participant nguồn, trùng mã hội thoại giữa hai tenant, cuộc bị chặn, máy lẻ nguồn trống và ranh giới 00:00 giờ Việt Nam.
- PostgreSQL/PGlite đối chiếu 11 ca truy vấn trước và sau khi lọc sớm, gồm bộ phận 66 người, giới hạn kết quả tìm có từ khóa, bộ phận trống, khác tenant và trang theo offset. Câu SQL trong hướng dẫn DBeaver được thử với hai dạng JSON Chatd. Frontend hiển thị lỗi hết hạn và cho thử lại đúng bộ phận.
- 196 ca backend, 364 ca frontend, lint, kiến trúc, từ điển, định dạng và build đạt. Chưa đo thời gian truy vấn trên dữ liệu công ty.

## Kiểm chứng lối tắt Quản trị

- Backend kiểm tra phiên Web hợp lệ của cả hai vai trò, nhân viên thường, email lấy từ hồ sơ Single ID, tài khoản chuyển site đang chờ và phiên Admin độc lập. Gọi API lối tắt không cấp cookie phiên Admin.
- Frontend kiểm tra lối tắt chỉ hiện sau khi backend xác nhận UUID, dùng `_blank` và `noopener noreferrer`, rồi ẩn khi phiên gọi bị thu hồi. 196 ca backend và 363 ca frontend đạt. Định dạng, lint, kiểm tra kiến trúc, từ điển và bản dựng Vite đạt.

## Kiểm chứng tổng tài khoản theo ngày và phím số 1

- PostgreSQL/PGlite kiểm tra ngày thiếu mẫu, site có 0 tài khoản, cộng V1 và V3 khi cả hai có số, giữ giá trị đã lưu trước lượt ghi cũ đến muộn, và giữ tổng tài khoản khi chốt hoạt động bổ sung. Báo cáo thử cho hôm qua 500 và hôm nay 600. Kiểm tra lịch ghi gần nửa đêm theo giờ Việt Nam.
- Kiểm thử frontend xác nhận thẻ lấy ngày cuối kỳ, bảng và clipboard có số từng ngày. Phím `1` hiện dấu chấm và sự kiện vẫn gửi số `1`.
- 195 ca backend, 362 ca frontend, lint, kiến trúc, từ điển và bản dựng Vite đạt. Chưa chạy tác vụ chụp trên cơ sở dữ liệu công ty.

## Kiểm chứng âm thanh và nhãn cuộc gọi nhỡ

- Kiểm tra mic mặc định và mic đã chọn đều yêu cầu tự cân mức thu. Khởi tạo thiết bị phát đặt âm lượng của SDK ở `1`. Ca nghe máy khi bên gọi hủy vẫn giải phóng track mic.
- Kiểm tra ba CDR gồm cuộc gọi nhỡ, cuộc gọi đến đã nghe và cuộc gọi đi bị từ chối. Chỉ cuộc gọi nhỡ có lớp chữ đỏ và nhãn riêng. Giờ gọi và thời lượng vẫn nằm ở cột phải.
- 361 ca kiểm thử frontend đạt. Kiểm tra lint, kiến trúc, từ điển, định dạng và bản dựng Vite đều đạt.
- Chưa đo âm lượng thực tế trên tai nghe của người dùng. Để đối chiếu, thử nghe một cuộc gọi đến và thực hiện một cuộc gọi đi trên thiết bị đang nghe nhỏ.

## Kiểm chứng thông báo cuộc gọi trên Windows

- Kiểm tra bốn ca cho phép theo thao tác người dùng, chỉ hiện một banner mỗi cuộc gọi, bỏ qua yêu cầu đến sau khi cuộc gọi kết thúc và chỉ focus đúng tab gốc trong mô phỏng nhiều tab. Worker bỏ qua lượt bấm đã hết hạn hoặc khi tab gốc đã đóng.
- 359 test frontend, lint, kiến trúc, i18n, định dạng và bản dựng Vite đều đạt. Edge headless đã đăng ký worker từ bản build và xác nhận tạo, đóng được thông báo qua API trình duyệt.
- Khi máy chủ mô phỏng trả `text/html` ở URL worker, Edge từ chối đăng ký dù trạng thái quyền là `granted`, rồi phát sự kiện `show` cho banner trực tiếp từ tab. Ca Vitest mô phỏng lỗi chứng chỉ khi đăng ký worker, xác nhận SmartCall giữ lựa chọn Bật, hiện một banner từ tab đang gọi, và bỏ qua cú bấm sau khi cuộc gọi kết thúc. Bản dựng và 362 ca kiểm thử frontend đạt.
- Kiểm tra cuộc gọi đến trong lúc worker chưa khởi động: banner xuất hiện qua tab trước khi promise đăng ký hoàn tất, không phát trùng sau khi worker sẵn sàng. Ca click kiểm tra chặn hành động mặc định, yêu cầu focus tab hiện tại và không gọi `window.open`. Chưa kiểm tra cú bấm trên banner thật khi Edge thu nhỏ trên máy công ty.
- Ca lặp cùng SIP ID sau khi state tạm trống chỉ hiện một banner. Bấm lại banner của cuộc gọi đó chỉ yêu cầu focus một lần. Phiên SIP mới từ cùng máy lẻ vẫn hiện banner riêng. Edge headless thử xác nhận thời gian worker gửi banner là 1 ms trên loopback, không đo thời gian Windows đưa cửa sổ lên trước. Bản dựng và 362 ca kiểm thử frontend đạt.
- Bản triển khai bỏ log và gói tin đo độ trễ thông thường, giữ cảnh báo khi quyền hoặc worker gặp lỗi. Trên Edge của máy công ty, kiểm tra `incoming-call-worker.js` đã kích hoạt trong DevTools → Application → Service Workers rồi thử bấm banner từ tab khác và khi cửa sổ thu nhỏ.
- Để kiểm tra thao tác thực tế, bật thông báo trong Cài đặt, chuyển sang một ứng dụng khác rồi nhận cuộc gọi. Bấm banner khi còn đổ chuông và kiểm tra trình duyệt đưa đúng tab SmartCall lên trước cùng popup Nghe / Từ chối. Chưa kiểm tra thao tác này trên Windows với máy chủ công ty.

## Kiểm chứng Liên hệ gần đây và Yêu thích sau khi xóa tài khoản hoặc máy lẻ

- Kiểm tra một lô gồm UUID đã xóa, tài khoản mất máy lẻ và tài khoản còn tồn tại. Phản hồi lỗi giữ danh sách hiện có. Phản hồi thành công gỡ đúng mục, cập nhật máy lẻ mới và giữ liên hệ được chọn trong lúc đang chờ. Sau khi xóa cache RAM, danh sách vẫn đọc đúng từ bộ nhớ trình duyệt.
- Kiểm tra `CallsView` gọi xác minh khi mở Gần đây và lấy lại focus. Với Yêu thích, mô phỏng Dird trả mục cũ, lỗi truy vấn sau khi đã lọc, dữ liệu cá nhân cùng danh sách và lượt đọc đến sau thao tác bỏ dấu sao.
- 355 test frontend, lint, kiến trúc, i18n, định dạng và bản dựng Vite đều đạt.

## Kiểm chứng xác minh hồ sơ Lịch sử và biểu tượng điện thoại

- Mô phỏng tài khoản rời site khi CDR vẫn còn, mở lại tab qua `KeepAlive` và bấm Làm mới. Kiểm tra hồ sơ giữ nguyên khi `/members` lỗi mạng, sau đó ẩn tên, ảnh và bộ phận khi `/members` trả lô hợp lệ không chứa UUID cũ. Danh sách Lịch sử vẫn giữ máy lẻ và cache danh bạ dùng chung vẫn còn hồ sơ cũ.
- Kiểm tra các dấu hiệu điện thoại trong nhiều dạng phản hồi Chatd, cùng trường hợp ngoại tuyến và thiếu Presence. Kiểm tra giao diện Admin chỉ gắn biểu tượng cho dòng có tín hiệu điện thoại và đang trực tuyến.
- Bộ kiểm thử cục bộ đạt 195 ca backend và 353 ca frontend. Lint, kiến trúc, i18n, định dạng, bản dựng Vite và `git diff --check` đạt. Chưa đối chiếu tín hiệu điện thoại từ phiên Admin trên tổng đài công ty.

## Kiểm chứng chốt thống kê theo ngày

- Chạy các câu SQL của backend trên PostgreSQL WASM cục bộ. Đối chiếu báo cáo trước và sau khi chốt cho ngày hiện tại, ngày cũ, từng site và cả hai site. Kiểm tra gộp mốc Web/SIP, gửi lại mã lượt mở, sự kiện đến trễ và giữ dữ liệu chi tiết khi ghi tổng hợp thất bại.
- Bộ kiểm thử backend 194 ca và frontend 352 ca đạt. Lint, kiến trúc, i18n, bản dựng Vite và `git diff --check` đạt. Chưa chạy tác vụ chốt trên DB công ty.

## Kiểm chứng khoảng ngày và file Excel thống kê

- Chạy SQL trên PostgreSQL WASM để kiểm tra biên 00:00 Việt Nam, lọc theo site, tổng online khử trùng giữa các ngày, gộp CDR nhóm và cuộc không có dữ liệu người tham gia. Bộ test backend 190 ca và bộ test frontend 351 ca đạt, cùng lint, kiến trúc, đối chiếu từ điển, định dạng và bản dựng Vite.
- Mở Admin mô phỏng trên Edge, chọn V3 và khoảng ba ngày. Kiểm tra nút xuất giữ bộ lọc đang áp dụng nếu ngày nháp chưa được gửi. File tải xuống mở được bằng openpyxl, gồm đúng ba ngày, bảy cột lịch sử, kiểu ngày và kiểu số, không có danh sách tài khoản. Giao diện ở 390 px không tràn khung.

## Kiểm chứng tab Thống kê Admin

- 351 test frontend tại 32 file và bản dựng Vite đạt. Ca ghi hoạt động Web xác nhận SIP online thoáng qua khi lượt mở đang chờ ACK vẫn được ghi đúng một lần. Lint, kiến trúc, đủ khóa ngôn ngữ và định dạng đạt.
- 190 test backend đạt. Kiểm tra API mô phỏng thêm các trường hợp thiếu phiên Admin, thiếu CSRF, site không khớp, lọc V1/V3, trạng thái chưa xác định và nguồn CDR tạm lỗi. Chạy SQL trên PostgreSQL WASM để kiểm tra biên ngày Việt Nam, gộp CDR theo tenant và mã cuộc, trạng thái từng người nhận, retry lượt mở và đếm online duy nhất qua hai site.
- Preview Admin với dữ liệu mô phỏng đã kiểm tra bộ lọc Tất cả/V3, chọn ngày, lọc trạng thái, tự làm mới và dừng khi chuyển tab, cùng bố cục ở 390 px. Số liệu tổng đài thực tế và quyền đọc hai bảng CDR chưa được kiểm tra trên server công ty.

## Kiểm chứng tìm tiếng Việt không dấu trên Android

- Chạy SQL trên PostgreSQL WASM cục bộ với schema UUID dạng `varchar` và `uuid`. Kiểm tra từ khóa có dấu, không dấu, dạng tổ hợp Unicode, ký tự tìm kiếm nguyên văn, email khớp chính xác và giới hạn tenant. Ví dụ `dung` tìm được `Dũng`, kể cả khi phần trước `@` của email là tên khác.
- Bộ test backend đạt 190 ca, gồm ca gọi `/api/v1/search` với tên và bộ phận có hoặc không dấu. `git diff --check` đạt.

## Kiểm chứng icon lịch sử

- Vitest đối chiếu icon trong danh sách và ở tab Nhỡ với các bản ghi gọi đến đã nghe, gọi đi, gọi đến bị nhỡ và gọi đi bị từ chối. Tab Nhỡ chỉ giữ bản ghi khớp tiêu chí hiện hành.
- `npm --prefix frontend run check` đạt 337 test tại 31 file và bản dựng Vite. Kiểm tra định dạng và `git diff --check` đạt.

## Kiểm chứng trạng thái thành viên và thông báo nhóm

- Vitest kiểm tra chấm kết nối trong hộp sửa nhóm, mục đã rời danh bạ và cập nhật khi WebSocket nối lại. Kiểm tra cảnh báo khi cả nhóm ngoại tuyến, xác nhận lưu sau phản hồi backend và tự ẩn sau 4 giây.
- `npm --prefix frontend run check` đạt 336 test tại 31 file và bản dựng Vite. Kiểm tra định dạng và `git diff --check` đạt.

## Kiểm chứng bàn phím số trong cuộc gọi

- Vitest kiểm tra ô nhập, phím số, nút xóa và nút gọi ở trạng thái đổ chuông, gọi một-một và gọi nhóm. Sự kiện bấm còn đến sau lúc khóa không phát âm, đổi số hoặc gọi chồng. Khi cuộc gọi kết thúc, bấm phím lại cập nhật ô nhập và phát âm phản hồi cục bộ.
- `npm --prefix frontend run check` đạt 334 test tại 31 file và bản dựng Vite. Kiểm tra định dạng và `git diff --check` đạt.

## Kiểm chứng lời mời và nhánh nhóm nghe muộn

- Dùng Edge với ảnh PNG mô phỏng ngang, dọc và vuông. Kiểm tra bốn avatar cùng hàng, kích thước 44 × 44 px, ảnh cắt theo tỉ lệ gốc, nhãn và nút nghe/từ chối ở màn 320 px và desktop. Đối chiếu checkbox mời với checkbox chọn đồng nghiệp và thử bấm trực tiếp.
- Vitest kiểm tra cả màn cuộc gọi đến và màn đàm thoại hiện đủ bốn avatar khi có bốn người, rồi chuyển thành ba avatar và nút `+2` khi có người thứ năm. Danh sách đầy đủ cập nhật theo số người còn lại. Màn đổ chuông có mười người trong hàng xem trước hiển thị `+7` và tự đóng danh sách khi hết thời gian đổ chuông.
- Vitest kiểm tra nạp tên D khi D còn đang được mời, nhóm đã lưu có C nghe sau B trong lúc Calld chậm, sự kiện kết thúc kênh chính trước ACK, D hết 30 giây, và nhánh C được thu hồi riêng khi ghép thất bại. Kiểm tra xóa hội nghị chỉ có hiệu lực khi khớp đúng ID.
- `npm --prefix frontend run check` đạt 333 test tại 31 file và bản dựng Vite. `npm --prefix frontend run format:check` và `git diff --check` đạt. Kiểm thử SIP và Calld dùng mô phỏng, chưa đo âm thanh trên tổng đài công ty.

## Kiểm chứng tìm nhóm đã lưu theo tên

- Kiểm tra từ khóa thiếu dấu hoặc viết hoa, kết quả rỗng, xóa từ khóa, focus bàn phím và số lần gọi API. Thử bố cục ở 320, 390 và 1280 px trên Edge với tiếng Việt, Anh và Hàn, đồng thời mở và đóng form tạo nhóm sau khi lọc.
- `npm --prefix frontend run check` đạt 330 test tại 31 file và bản dựng Vite. `npm --prefix frontend run format:check` và `git diff --check` đạt.

## Kiểm chứng thanh lọc ngày Lịch sử

- Dùng Edge với dữ liệu mô phỏng ở 320, 390, 520, 800 và 1280 px, gồm tiếng Việt, Anh và Hàn. Kiểm tra chọn hoặc bỏ ngày giữ nguyên chiều rộng ô tìm kiếm và chiều cao thanh lọc, nhãn ngày không xuống dòng, nút xóa không chồng lên icon lịch, lọc trả đúng kết quả và focus quay về ô ngày khi xóa.
- `npm --prefix frontend run check` đạt 329 test tại 31 file và bản dựng Vite. `npm --prefix frontend run format:check` và `git diff --check` đạt.

## Kiểm chứng giao diện Quản trị và Cài đặt trên màn nhỏ

- Dùng Edge với dữ liệu mô phỏng để kiểm tra Quản trị ở 320, 390 và 1280 px. Kiểm tra tab hai cột, nút Thêm người dùng, form mở ở giữa, khung co khi có một kết quả và vùng cuộn giữ ô tìm kiếm khi có 20 kết quả. Kiểm tra nhãn tab tiếng Việt, Anh và Hàn.
- Kiểm tra Cài đặt ở 320 và 1280 px, cùng khung cao 400 px để xác nhận thanh mic, trạng thái, cuộn nội dung và nút Lưu đều sử dụng được. Bộ kiểm thử component kiểm tra gửi lựa chọn thiết bị, thử loa và lưu cài đặt bằng thiết bị mô phỏng.
- `npm --prefix frontend run check` đạt 329 test tại 31 file và bản dựng Vite. `npm --prefix frontend run format:check` và `git diff --check` đạt.

## Kiểm chứng khôi phục lời mời khi lỡ Presence qua WebSocket

- Kiểm tra cache chỉ có `GROUP`, SIP đến trước REST mới, Mobile không phát lại WebSocket, người nhận được xác nhận sau khi nghe và người còn chờ giữ ở danh sách riêng.
- Kiểm tra GET cũ đến sau socket, UUID sai, INVITE trùng, cache còn roster của phòng cũ, sự kiện đường dây không làm mới status, host rút lời mời, từ chối hoặc hết thời gian chờ và chuyển cuộc. Nhánh đầu của nhóm đã lưu chờ Chatd, vẫn gọi khi Chatd từ chối, bỏ quay nếu chủ nhóm đã cúp.
- `npm --prefix frontend run check` đạt 329 test tại 31 file và bản dựng Vite. `npm --prefix frontend run format:check` và `git diff --check` đạt. Kiểm thử dùng SIP và Chatd mô phỏng, chưa gọi trực tiếp với Android trên tổng đài công ty.

## Kiểm chứng giao diện Lịch sử đồng bộ với Gọi điện và Danh bạ

- Đối chiếu hai màn bằng Edge với dữ liệu mô phỏng. Kiểm tra bố cục ở 320, 390 và 1440 px, tab Gọi nhỡ, tìm theo máy lẻ, xóa từ khóa, lọc ngày, bỏ lọc và làm mới.
- `npm --prefix frontend run check` đạt 316 test tại 31 file và bản dựng Vite. `npm --prefix frontend run format:check` và `git diff --check` đạt.

## Kiểm chứng tên và giới hạn 50 bản ghi trong Lịch sử

- Kiểm tra CDR của UUID đã xóa kể cả khi số được cấp cho UUID mới, CDR nội bộ thiếu UUID, hồ sơ còn tồn tại và trường hợp số ngoài. Kiểm tra tối đa 50 dòng sau khi ghép 50 CDR với cuộc gọi tạm gần nhất trong RAM.
- `npm --prefix frontend run check` đạt 316 test tại 31 file và bản dựng Vite. `npm --prefix frontend run format:check` và `git diff --check` đạt.

## Kiểm chứng Presence đi trước SIP khi B mời D

- Tái hiện host quay D trước ACK Presence và máy đang đổ chuông mất D khi nhận revision cũ sau SIP. Hai ca đều thất bại trước bản sửa và đạt sau bản sửa. Ca hồi quy cũng xác nhận cúp trong lúc đợi Chatd sẽ không quay SIP sau đó.
- `npm --prefix frontend run check` đạt 314 test tại 31 file và bản dựng Vite. `npm --prefix frontend run format:check` và `git diff --check` đạt. Chưa thử lại trên tổng đài công ty.

## Kiểm chứng làm mới phiên Web tại mốc một giờ

- Tái hiện SDK trả phiên hợp lệ nhưng thiếu refresh token, sau đó tổng đài giả trả 404 cho access token ở mốc một giờ. Ca này bị đăng xuất trước bản sửa và giữ được phiên sau bản sửa. Ca khôi phục SDK cũng kiểm tra trường hợp tổng đài trả refresh token mới.
- `npm --prefix frontend run check` đạt 311 test tại 31 file và bản dựng Vite. `npm --prefix frontend run format:check` và `git diff --check` đạt. Chưa đo thời hạn phiên trên tổng đài công ty.

## Kiểm chứng avatar trên màn nhận lời mời nhóm

- Đã kiểm tra Presence đến trước SIP, trường hợp host thêm người khi máy nhận còn đổ chuông và cập nhật avatar khi một người bị gỡ khỏi lời mời. Các ca gọi từ nhóm đã lưu và nâng 1–1 thành nhóm đều qua bộ test frontend.
- `npm --prefix frontend run check` đạt 309 test tại 31 file và bản dựng Vite. `npm --prefix frontend run format:check` và `git diff --check` đạt. Chưa thử trên tổng đài công ty.

## Kiểm chứng gọi nhóm đã lưu với bốn liên hệ

- Kiểm thử bấm Gọi từ danh sách nhóm, vòng đời nhánh SIP/Calld giả và khung avatar Vue, gồm bốn avatar ban đầu và cập nhật sau khi từ chối, hết giờ hoặc rời phòng. Luồng 1–1 mời thêm người vẫn qua ca hồi quy.
- `npm --prefix frontend run check` đạt 308 test tại 31 file và bản dựng Vite. `npm --prefix frontend run format:check` và `git diff --check` đạt. Chưa thử cuộc gọi trên tổng đài công ty.

## Kiểm chứng danh sách cuộc gọi nhóm giữa Web và Mobile

- `npm --prefix frontend run check` đạt lint, kiến trúc, i18n, 306 test tại 31 file và bản dựng Vite. `npm --prefix frontend run format:check` đạt.
- Kiểm thử dùng SDK và Presence giả. Các ca trọng tâm bao gồm A/B giữ màn 1–1 trong lúc C/D đang chờ, Web nhận lời mời Mobile, chỉ công bố người đã ghép sau ACK Calld và xin lại snapshot một lần. Chưa gọi trực tiếp thiết bị Android với tổng đài công ty.

## Kiểm chứng gom tên hiển thị thương hiệu về `APP_BRAND` (`SmartCall 2.0`) (Đợt 11)

- **Backend**: `.\backend\.venv\Scripts\python.exe -X utf8 -m unittest discover -s backend\tests -p "test_*.py" -v` đạt **177/177 ca** (0 skipped); `.\backend\.venv\Scripts\python.exe -m pip check` đạt (`No broken requirements found.`).
- **Frontend & Kiểm tra chéo**: `npm --prefix frontend run format:check` đạt (`All matched files use Prettier code style!`); `npm --prefix frontend run check` đạt toàn bộ (`eslint src`, `check:architecture` **61 module Web**, `check:i18n` **651 key** `vi`/`en`/`ko`, `vitest run` **276/276 ca / 30 file** gồm ca mới kiểm tra `APP_BRAND` trên `AppHeader`, `SettingsModal` và cả 3 ngôn ngữ `vi`/`en`/`ko` trong `tests/components/feature-views.test.js`, cùng cập nhật đối chiếu `APP_BRAND` trong `admin-approval.test.js`, `admin-releases.test.js`, `single-id-callback.test.js`, `vite build` **396 modules**); `frontend/dist/index.html` và `.refactor-tmp/smartcall-demo/*.html` từ `node frontend/tests/group-ui-preview/build.mjs` (**93 modules**) đều mang `<title>SmartCall 2.0...</title>`; `git diff --check` đạt `0`.

## Kiểm chứng tách HTTP client `lifespan` và nhãn `AI Transformation Part` tiếng Việt (Đợt 10)

- **Backend**: `.\backend\.venv\Scripts\python.exe -X utf8 -m unittest discover -s backend\tests -p "test_*.py" -v` đạt **177/177 ca** (0 skipped, gồm ca mới `test_lifespan_separates_wazo_verify_false_from_oidc_and_avatar_clients` trong `backend/tests/test_server_config.py` kiểm chứng `lifespan()` tạo 3 `httpx.AsyncClient` riêng biệt với `verify=ssl.SSLContext` cho OIDC, `verify=False` cho `WazoClient` và `timeout=8`/`verify=avatar_verify` cho `avatar_client`); `.\backend\.venv\Scripts\python.exe -m pip check` đạt (`No broken requirements found.`).
- **Frontend & Kiểm tra chéo**: `npm --prefix frontend run format:check` đạt (`All matched files use Prettier code style!`); `npm --prefix frontend run check` đạt toàn bộ (`eslint src`, `check:architecture` **60 module Web**, `check:i18n` **648 key** `vi`/`en`/`ko`, `vitest run` **275/275 ca / 30 file** gồm kiểm tra `.dept-line` của `AppSidebar` hiển thị `'AI Transformation Part'` ở locale `vi` trong `tests/components/feature-views.test.js`, `vite build` **395 modules**), `node frontend/tests/group-ui-preview/build.mjs` (**92 modules**) và `git diff --check` đều đạt. Chưa thử khởi động kết nối trực tiếp tới máy chủ Wazo thật sau đợt sửa này.

## Kiểm chứng kéo dài phiên `/admin` và tự chuyển SSO khi hết phiên (Đợt 9)

- **Backend**: `.\backend\.venv\Scripts\python.exe -X utf8 -m unittest discover -s backend\tests -p "test_*.py" -v` đạt **176/176 ca** (0 skipped, gồm ca mới `test_admin_session_ttl_defaults_env_and_validation` trong `backend/tests/test_server_config.py` kiểm chứng mặc định `43200`s, fallback khi trống, đọc `SMARTCALL_ADMIN_SESSION_TTL` và chặn `bool`/ngoài ngưỡng `60..86400`; cùng ca mới `test_admin_session_persists_beyond_short_idp_token_expiry` trong `backend/tests/test_admin_approval.py` kiểm chứng `Max-Age`, `expires_at` và truy cập `/api/admin/me` + `/api/admin/sites` vẫn hợp lệ sau 1000s vượt xa `id_token` 180s từ IdP, đồng thời bị thu hồi ngay `403 ADMIN_ACCESS_DENIED` khi xóa khỏi bảng `admin_users`); `.\backend\.venv\Scripts\python.exe -m pip check` đạt (`No broken requirements found.`); kiểm chứng `Settings()` và `Settings(_env_file='backend/.env.example')` khớp đủ **55 biến** với `admin_session_ttl == 43200`.
- **Frontend & Kiểm tra chéo**: `npm --prefix frontend run format:check` đạt (`All matched files use Prettier code style!`); `npm --prefix frontend run check` đạt toàn bộ (`eslint src`, `check:architecture` **60 module Web**, `check:i18n` **648 key** `vi`/`en`/`ko`, `vitest run` **275/275 ca / 30 file** gồm ca mới `AdminView tự chuyển sang SSO khi 401 ADMIN_SINGLE_ID_REQUIRED giữa lúc thao tác và dừng báo lỗi khi ADMIN_ACCESS_DENIED` trong `tests/components/admin-approval.test.js`, `vite build` **395 modules**), `node frontend/tests/group-ui-preview/build.mjs` (**92 modules**) và `git diff --check` đều đạt. Chưa chạy thử trực tiếp trên trình duyệt kết nối Single ID/Wazo thật sau đợt sửa này.

## Kiểm chứng tự chọn sẵn bộ phận của người dùng trong `DirectoryPanel` (Đợt 8)

- **Frontend & Kiểm tra chéo**: `npm --prefix frontend run format:check` đạt (`All matched files use Prettier code style!`); `npm --prefix frontend run check` đạt toàn bộ (`eslint src`, `check:architecture` **60 module Web**, `check:i18n` **648 key** `vi`/`en`/`ko`, `vitest run` **274/274 ca / 30 file** gồm 2 ca mới trong `tests/components/directory-page-contract.test.js` kiểm chứng tự chọn sẵn `defaultDepartment` theo hồ sơ Single ID, chuẩn hóa khoảng trắng/ngoặc/gạch, tự làm mới cache 1 lần khi thiếu bộ phận mặc định, dùng `fallbackDepartment` từ `confdUser.description`, giữ nguyên lựa chọn thủ công nếu người dùng tự bỏ/đổi, cập nhật khi đổi tài khoản, và không tự lọc ở `adminMode`, `vite build` **395 modules**), `node frontend/tests/group-ui-preview/build.mjs` (**92 modules**) và `git diff --check` đều đạt. Chưa chạy thử trực tiếp trên trình duyệt kết nối Single ID/Wazo thật sau đợt sửa này.

## Kiểm chứng bổ sung log lỗi Backend/Frontend và sửa giao diện `AddParticipantModal` (Đợt 7)

- **Backend**: `.\backend\.venv\Scripts\python.exe -X utf8 -m unittest discover -s backend\tests -p "test_*.py" -v` đạt **174/174 ca** (0 skipped, gồm **4/4 ca** mới trong `backend/tests/test_error_logging.py` kiểm chứng `handle_http_failure()`, `upstream_failure()`, `_sanitize_log_token()` và `avatar.fetch_avatar()` ghi log lên `uvicorn.error` không lộ bí mật/query token); `.\backend\.venv\Scripts\python.exe -m pip check` đạt (`No broken requirements found.`).
- **Frontend & Kiểm tra chéo**: `npm --prefix frontend run format:check` đạt (`All matched files use Prettier code style!`); `npm --prefix frontend run check` đạt toàn bộ (`eslint src`, `check:architecture` **60 module Web**, `check:i18n` **648 key** `vi`/`en`/`ko`, `vitest run` **272/272 ca / 30 file** gồm 2 ca mới trong `tests/components/calls-layout.test.js` cho `.add-participant-selected`/`.add-selected-chip` và `AppToast` ghi log `error`/`warning`, cùng 1 ca mới trong `tests/unit/services.test.js` cho `requestSmartCall`/`requestSingleId` ghi log lỗi qua `loggerService`, `vite build` **395 modules**), `node frontend/tests/group-ui-preview/build.mjs` (**92 modules**) và `git diff --check` đều đạt. Chưa chạy thử trực tiếp trên trình duyệt/máy chủ tổng đài thật sau đợt sửa này.

## Kiểm chứng cấu hình host/port/reload Uvicorn và đồng bộ `.env` / `.env.example` (Đợt 6)

- **Backend**: `.\backend\.venv\Scripts\python.exe -X utf8 -m unittest discover -s backend\tests -p "test_*.py" -v` đạt **170/170 ca** (0 skipped, gồm **4/4 ca** mới trong `backend/tests/test_server_config.py` kiểm chứng giá trị mặc định `127.0.0.1:8801`/`reload=True`, fallback khi biến môi trường bỏ trống, đọc biến `SMARTCALL_HOST`/`SMARTCALL_PORT`/`SMARTCALL_RELOAD`, từ chối host có khoảng trắng và port không hợp lệ hoặc kiểu `bool`, và kiểm chứng `main.run_server()` truyền đúng cấu hình từ `app.state.settings` sang `uvicorn.run`; đồng thời kiểm chứng `Settings()` và `Settings(_env_file='backend/.env.example')` nạp hợp lệ và khớp đủ **54 biến** giữa `backend/.env` và `backend/.env.example` với `SMARTCALL_SITES_JSON` gồm `['lancompany', 'v1', 'v3']`); `.\backend\.venv\Scripts\python.exe -m pip check` đạt (`No broken requirements found.`).
- **Frontend & Kiểm tra chéo**: `npm --prefix frontend run format:check` đạt (`All matched files use Prettier code style!`); `npm --prefix frontend run check` đạt toàn bộ (`eslint src`, `check:architecture` **60 module Web**, `check:i18n` **648 key** `vi`/`en`/`ko`, `vitest run` **269/269 ca / 30 file**, `vite build` **395 modules**). Chưa chạy khởi động trực tiếp `python backend/main.py` trên máy chủ triển khai đích.

## Kiểm chứng luồng History, chống lệch Avatar/Gọi lại và chuẩn hóa toàn bộ tên hiển thị (Đợt 5)

- **Backend**: `.\backend\.venv\Scripts\python.exe -X utf8 -m unittest discover -s backend\tests -p "test_*.py" -v` đạt **166/166 ca** (0 skipped, sau khi thống nhất `contact_name()` trong `backend/directory.py` dùng chung ưu tiên `lastname + firstname`); `.\backend\.venv\Scripts\python.exe -m pip check` đạt (`No broken requirements found.`).
- **Frontend & Kiểm tra chéo**: `npm --prefix frontend run format:check` đạt (`All matched files use Prettier code style!`); `npm --prefix frontend run check` đạt toàn bộ (`eslint src`, `check:architecture` **60 module Web**, `check:i18n` **648 key** `vi`/`en`/`ko`, `vitest run` **269/269 ca / 30 file** gồm 3 ca mới trong `tests/unit/history-enrichment.test.js` cho tên ngược CDR, làm mới giữ bản ghi tạm/lỗi mạng, chặn lệch `peerUuid` + gọi lại liên tiếp, và đồng bộ tên Yêu thích Web qua `_mergeContactFields`, cùng 2 ca mới trong `tests/unit/outgoing-calls.test.js` cho `_syncActiveCallIdentity` khi chuyển nhánh nhóm và ưu tiên tên danh bạ khi có cuộc gọi đến, `vite build` **395 modules**) và `node frontend/tests/group-ui-preview/build.mjs` (**92 modules**). Chưa thử trực tiếp trên máy chủ Call-Logd/Wazo thật sau đợt sửa này.

## Kiểm chứng chuẩn hóa tên `lastname + firstname` cho API Yêu thích (Đợt 4)

- **Backend**: `.\backend\.venv\Scripts\python.exe -X utf8 -m unittest discover -s backend\tests -p "test_*.py" -v` đạt **166/166 ca** (0 skipped, gồm cập nhật `test_app_favorites_use_the_callers_wazo_token`, `test_app_favorite_user_enriches_missing_fields_and_falls_back_safely` và ca mới `test_favorite_endpoints_normalize_reversed_dird_names_and_keep_external_fallback` trong `backend/tests/test_directory_calls.py` kiểm chứng cả `GET /api/favorite/user` lẫn `GET /api/v1/favorite/user` dựng lại `name` theo `lastname + firstname` khi Dird trả tên ngược kể cả đã có đủ `number`/`email`/`department`, giữ nguyên `name` cho liên hệ ngoài thiếu họ tên tách rời, và fallback an toàn khi PostgreSQL tạm lỗi); `.\backend\.venv\Scripts\python.exe -m pip check` đạt (`No broken requirements found.`).
- **Frontend & Kiểm tra hồi quy**: `npm --prefix frontend run check` đạt toàn bộ (`eslint src`, `check:architecture` **60 module Web**, `check:i18n` **648 key** `vi`/`en`/`ko`, `vitest run` **264/264 ca / 30 file**, `vite build` **395 modules**); `git diff --check` đạt không lỗi định dạng dòng; chưa thử trực tiếp trên máy chủ Dird/PostgreSQL thật sau sửa đổi.

## Kiểm chứng quản lý phát hành APK, trang `/download`, bỏ DND và bỏ nút Single ID ở `/admin` (Đợt 3)

- **Backend**: `.\backend\.venv\Scripts\python.exe -X utf8 -m unittest discover -s backend\tests -p "test_*.py" -v` đạt **165/165 ca** (0 skipped, gồm **6/6 ca** mới trong `backend/tests/test_releases.py` kiểm chứng cấu hình APK, CRUD & thứ tự `app_releases`, stream upload + SHA-256, `GET /api/v1/check-update` đủ 10 trường JSON + trạng thái chưa có bản phát hành, `GET /api/v1/apk/{file_name}` trả `application/vnd.android.package-archive`, chặn path traversal/symlink, xóa bản ghi + file vật lý và dọn file tạm khi lỗi dung lượng/DB; toàn bộ kiểm thử PostgreSQL, Redis, IdP và Wazo chạy trên dữ liệu mô phỏng trong RAM); `.\backend\.venv\Scripts\python.exe -m pip check` đạt (`No broken requirements found.`).
- **Frontend & Kiểm tra chéo**: `npm --prefix frontend run check` đạt toàn bộ các bước: `eslint src` (0 lỗi / 0 cảnh báo), `check:architecture` (**60 module Web**, không import thiếu, cycle, HTTP trong SFC hay dấu vết pin/read cũ), `check:i18n` (**648 key** đồng bộ giữa `vi`, `en`, `ko`, gồm 11 mã lỗi `RELEASE_*`, không chữ viết trực tiếp trong template), `vitest run` (**264/264 ca / 30 file**, gồm 5 ca mới trong `tests/components/admin-releases.test.js`, các ca cập nhật trong `tests/components/admin-approval.test.js`, `tests/components/feature-views.test.js`, `tests/unit/history-enrichment.test.js` và `tests/unit/outgoing-calls.test.js`) và `vite build` (**395 modules**); `npm --prefix frontend run format:check` (`All matched files use Prettier code style!`), `node frontend/tests/group-ui-preview/build.mjs` (**92 modules**) và `git diff --check` đều đạt. Đã kiểm tra chéo hợp đồng payload 10 trường giữa `backend/releases.py` và `releaseService.js`, xác nhận `AdminView.vue` bỏ nút Single ID trên màn `!adminUser`, và quét mã nguồn sản phẩm không còn `status-busy`, `headerUi.dnd`, `logic.presence.dnd` hay nhánh `'dnd'`; chưa chạy thử trực tiếp trên máy chủ IdP, Wazo, PostgreSQL công ty và thiết bị Android thật sau đợt sửa này.

## Kiểm chứng dọn nhánh thừa, tách `provision()` / `execute_site_change()`, khôi phục hiệu ứng đổ chuông và gỡ script cũ (Đợt 2)

- **Backend**: `.\backend\.venv\Scripts\python.exe -X utf8 -m unittest discover -s backend\tests -p "test_*.py" -v` đạt **159/159 ca** (đã gỡ 3 ca của `SqliteToPostgresMigrationTests` cùng hai script `migrate_sqlite_to_postgres.py` và `seed_wazo_test_users.py`, bổ sung ca kiểm chứng nâng cấp DB cũ không seed lại email `enabled=FALSE` khi hết `super_admin` và ca giải phóng `site_lock` khi khóa `provision` ném lỗi Redis; toàn bộ kiểm thử PostgreSQL, `call_groups`, Admin, đa site V1/V3, `provision()`, `execute_site_change()`, `/api/v1/*`, `/api/directory/contacts`, `/api/admin/directory/contacts` và `/api/user` đạt với dữ liệu mô phỏng PostgreSQL, Redis, IdP và Wazo trong RAM); `.\backend\.venv\Scripts\python.exe -m pip check` không báo lỗi phụ thuộc.
- **Frontend**: `npm --prefix frontend run check` (`eslint src`, `check:architecture` **57 module Web**, `check:i18n` **574 key vi/en/ko**, `vitest run` **258/258 ca / 29 file** gồm ca mới kiểm tra guard ACK thiếu `email` / `deleted !== true` khi thêm và xóa Admin, `vite build` **390 modules**), `npm --prefix frontend run format:check` và `node frontend/tests/group-ui-preview/build.mjs` (**89 modules**) đều đạt. Đã kiểm chứng trực tiếp CSS tỏa vòng xanh lá của `.contact-presence-dot.is-ringing` đối chiếu bản gốc; chưa chạy thử trực tiếp trên máy chủ IdP, Wazo và PostgreSQL công ty sau đợt sửa này.

## Kiểm chứng Single ID thuần cho /admin (Cách 1), Quản lý Admin và dọn dẹp PostgreSQL/Dird

- **Backend**: `.\backend\.venv\Scripts\python.exe -X utf8 -m unittest discover -s backend\tests -p "test_*.py" -v` đạt **161/161 ca** (mô phỏng PostgreSQL, Redis, IdP và Wazo trong RAM). Đã kiểm tra nâng cấp schema `smartcall.admin_users` từ bảng cũ (`ALTER TABLE ... DROP COLUMN IF EXISTS` với `issuer`, `subject`, `enabled`, xóa trước các dòng `enabled = FALSE` qua `information_schema.columns` trước khi bỏ cột `enabled`, và `ADD COLUMN IF NOT EXISTS grant_id`), giữ nguyên trạng thái xóa tài khoản `.env` khi khởi động lại nếu vẫn còn `super_admin` khác (`test_bootstrap_does_not_reseed_deleted_env_super_admin`), vô hiệu hóa ngay cookie Redis cũ khi xóa rồi tạo lại cùng email trước khi hết TTL (`grant_id`), bỏ qua kiểm tra lại `email_verified` tại `_finish_admin_sign_in()` sau khi `oidc.finish()` đã xác thực (lưu ý ở `OidcClient.build_profile()` tại `backend/oidc.py`, giá trị tường minh `email_verified=False` trong claims IdP vẫn bị chặn `403 EMAIL_NOT_VERIFIED`, còn thiếu claim sẽ được chấp nhận khi `SMARTCALL_IDP_REQUIRE_VERIFIED_EMAIL=false`), thêm/xóa tài khoản Admin bằng tên tài khoản trước `@` hoặc email đầy đủ, từ chối tự xóa (`409 ADMIN_ACCOUNT_SELF_DELETE`), khóa xóa tài khoản đang mở phiên ngay lập tức (`403 ADMIN_ACCESS_DENIED`), gỡ bỏ `/api/admin/login` (`404`), và chuyển lọc `presence` danh bạ Web sang snapshot PostgreSQL.
- **Frontend**: `npm --prefix frontend run check` (`eslint src`, `check:architecture` **57 module Web**, `check:i18n` **574 key vi/en/ko**, `vitest run` **257/257 ca / 29 file**, `vite build` **390 modules**) và `npm --prefix frontend run format:check` đều đạt; các ca Vitest Admin đã kiểm chứng tự chuyển hướng `/api/admin/sso/login` khi `401 ADMIN_SINGLE_ID_REQUIRED`, dừng ở thông báo `ADMIN_ACCESS_DENIED` khi IdP từ chối, ẩn tab Quản lý Admin với `admin` thường và thêm/xóa DB sau khi backend ACK với `super_admin`. Chưa thử trực tiếp trên máy chủ IdP và PostgreSQL công ty sau lượt sửa này.

## Kiểm chứng tab Quản lý Admin (trước Cách 1)

- 159 test backend đạt. Ca ASGI xác nhận chỉ Super Admin được đọc và ghi danh sách, kiểm tra CSRF, email đúng miền, email trùng, tự thu hồi, hủy phiên cũ sau khi thu hồi và cấp lại giữ liên kết Single ID. Ca khởi động lại xác nhận `.env` không kích hoạt lại tài khoản. Các câu SQL thêm từ `.env`, khóa bảng, đọc quyền, thêm và thu hồi chạy được trên PostgreSQL WASM cục bộ. Chưa thử với IdP công ty hoặc hai kết nối đồng thời trên PostgreSQL công ty.
- 258 test frontend đạt. Ca Vue kiểm tra tab ẩn với Admin thường, hiển thị với Super Admin và chỉ cập nhật tài khoản sau khi API xác nhận cấp hoặc thu hồi. ESLint, kiểm tra kiến trúc, 590 key bản dịch, Prettier và build đều đạt.

## Kiểm chứng Single ID cho Admin và bộ chọn ngôn ngữ

- 157 test backend đạt. Ca ASGI kiểm tra xác thực Single ID cho Admin, từ chối mật khẩu Admin khi bật Single ID, từ chối email chưa xác minh và subject khác, giữ giao dịch Web đang mở, kiểm tra CSRF và thu hồi quyền từ PostgreSQL. Câu SQL tạo bảng, gắn subject một lần, tra và thu hồi quyền chạy đạt trên PostgreSQL WASM cục bộ. Chưa thử với Single ID và cơ sở dữ liệu công ty.
- Edge kiểm tra bảy vị trí menu bằng dữ liệu mô phỏng ở 360 và 1280 px. Tất cả menu nằm trong viewport, nhận tương tác và đóng khi chọn, nhấn Escape hoặc bấm bên ngoài. Escape trả focus về nút.
- 257 test frontend, ESLint, kiểm tra kiến trúc, 565 key bản dịch, Prettier và build đạt. Vite còn cảnh báo kích thước chunk.

## Kiểm chứng màu trạng thái realtime trên Web

- Ca Vue với `DirectoryPanel` và handler WebSocket thật tái hiện snapshot cũ che `line_state` mới. Sau sửa, chấm và nút gọi đổi theo `ringing → talking → available` trên cùng kết quả tìm kiếm, không gửi lại API danh bạ.
- 257 test frontend đạt. Lint, kiến trúc, bản dịch, Prettier và build đạt. Sự kiện Wazo trong bài kiểm thử được mô phỏng, chưa thử cuộc gọi hai điện thoại trên tổng đài công ty.

## Kiểm chứng thông tin SIP trả cho Android

- 156 test backend đạt. Bài kiểm thử API xác nhận tài khoản mới nhận đúng cặp SIP, tài khoản cũ dùng cặp thực tế, chuyển site trả cặp của site đích, còn endpoint thiếu mật khẩu trả hai giá trị `null`. Phản hồi Auth đặt `no-store` và luồng Web không có trường mật khẩu SIP.
- Wazo được mô phỏng tại ranh giới HTTP. Chưa thử Android gửi SIP `REGISTER` trên tổng đài công ty.

## Kiểm chứng kiểu định danh Wazo

- Tái hiện hai lỗi `42883` với schema Wazo mô phỏng có `userfeatures.uuid` và `tenant_uuid` là `varchar`. Bản sửa để PostgreSQL suy kiểu tham số theo cột Wazo và chỉ đổi sang `text` khi ghép với bảng mã nhân viên SmartCall.
- Chạy lại câu SQL trên cả schema `varchar` và schema `uuid` cục bộ. Tìm email Android và tải thành viên Bộ phận Web đều đạt. 156 test backend đạt. Chưa kiểm tra trên PostgreSQL của công ty.

## Kiểm chứng tìm mới danh bạ Web

- Kiểm thử ASGI xác nhận tìm chung và xem thành viên Bộ phận đọc mới khi user đã bị xóa, menu tên bộ phận vẫn báo `cached`, đồng thời `/api/v1/users` và `/api/v1/search` giữ hợp đồng Android.
- Chạy câu SQL thật trên PostgreSQL WASM cục bộ với dữ liệu mô phỏng. Kiểm tra dấu tiếng Việt, tên bộ phận tiếng Hàn, ký tự `_` được so khớp nguyên văn, mã nhân viên có số 0 đầu, email legacy, cắt trang, loại chủ token và lọc tenant. Chưa chạy trên PostgreSQL của công ty.
- 156 test backend và 256 test frontend đạt, gồm các ca avatar và bổ sung hồ sơ theo UUID. Lint, bản dịch, kiến trúc, định dạng và build frontend đạt.

## Kiểm chứng sắp xếp route Web và Android

- So sánh trước và sau khi đổi thứ tự khai báo trong `main.py`. Nội dung AST của các khai báo, 43 route đã đăng ký (gồm route tài liệu FastAPI) và schema OpenAPI giống nhau.
- 156 test backend và 256 test frontend đạt. Lint, kiểm tra kiến trúc, bản dịch, định dạng, build và `pip check` đạt. Vitest và Vite dùng `--configLoader native` do trình nạp mặc định gặp lỗi quyền đọc đường dẫn trong sandbox Windows.

## Kiểm chứng danh bạ PostgreSQL cho Android

- 156 test backend đạt. Kiểm thử ASGI với pool PostgreSQL mô phỏng xác nhận Android thấy liên hệ biến mất ở lượt đọc tiếp theo, Web vẫn dùng snapshot cũ, token V3 chỉ thấy đúng tenant và UUID chủ token bị loại. Kiểm tra cả email khớp toàn bộ, tên khớp một phần và bộ lọc email Web giữ hành vi cũ.
- ESLint, kiểm tra kiến trúc, 559 key bản dịch, 256 test frontend và build đạt. Chưa chạy truy vấn hay gọi thử trên tổng đài của công ty.

## Kiểm chứng căn giữa form Admin và mặc định PostgreSQL

- Edge chạy bản Admin mô phỏng có áp dụng reset CSS của Web. Hộp thoại thêm người dùng nằm giữa vùng nội dung ở kích thước desktop và rộng 360 px. Kết quả tra cứu có chấm xanh hoặc xám, không lặp nhãn chữ bên cạnh.
- ESLint, kiểm tra kiến trúc và bản dịch, 256 test frontend và build đạt. 154 test backend đạt, gồm các fixture kiểm tra cả chế độ PostgreSQL và Dird. Chưa kiểm tra với môi trường tổng đài công ty.

## Kiểm chứng Android v1 đăng nhập theo package

- Unittest backend đạt 154 ca sau khi thay các ca thuộc API Android đã gỡ bằng các ca payload, reset và chuyển site. Kiểm tra mapping V1/V3, reject package lạ hoặc tenant ngoài cấu hình, payload sai tag, quá hạn, gửi lại, đăng nhập lại, bảo vệ tài khoản nguồn khi đích hết số và hoàn tất khi lần cấp ở site đích đầu tiên bị lỗi. Ca mô phỏng kiểm tra Web Single ID dùng được tài khoản Android sau chuyển site.
- Lint, kiến trúc, 559 key bản dịch, 256 test frontend và build đều đạt. Vite vẫn cảnh báo kích thước chunk production. Chưa chạy payload thật hoặc thao tác ghi lên tenant công ty.

## Kiểm chứng tương thích Android v1 và v2

- Unittest backend đạt 161 ca. Kiểm tra ASGI mô phỏng xác nhận v1 dùng tenant tổng đài cũ dù cấu hình đa site chọn tenant mặc định khác. Kiểm tra JSON login khi email chưa có, đăng ký tài khoản cũ/mới, khóa danh bạ, tìm kiếm và yêu thích.
- Kiểm tra đa site chạy ở các path v2, gồm cô lập danh bạ theo token và theo dõi yêu cầu bằng token mới sau khi Admin duyệt. Chưa đối chiếu response danh bạ với Android đang triển khai ở công ty. File đối chiếu chỉ cung cấp handler gọi `get_all_users()`, nên trường trong từng phần tử `data` dùng cấu trúc truy vấn Android hiện có.

## Kiểm chứng API site cho App

- Unittest backend đạt 160 ca. Ca ASGI mới kiểm tra cả ba route, gửi lại cùng tuyến, từ chối đọc yêu cầu của người khác và dùng token site đích đọc trạng thái sau khi chuyển. Luồng kiểm thử cũng xác nhận tài khoản chỉ dùng App có thể liên kết Single ID sau khi được chuyển.
- Wazo, Redis và PostgreSQL trong ca chuyển site được mô phỏng. Chưa duyệt yêu cầu trên tenant công ty.

## Kiểm chứng hộp thoại thêm người dùng và toast nhóm gọi

- Bản HTML mô phỏng chạy trên Edge. Kiểm tra site mặc định, focus vào email, đóng bằng Escape và trả focus, bố cục một cột ở 360 px, thêm và xóa user ở danh bạ, tạo, sửa, xóa và gọi nhóm. Toast lưu và xóa xuất hiện sau thao tác thành công, tự ẩn và không làm dịch danh sách.
- ESLint, kiểm tra kiến trúc và 559 key bản dịch đạt. Vitest đạt 256 ca khi dùng `--configLoader native`. Build frontend và hai bản HTML mô phỏng thành công. Vite còn cảnh báo kích thước chunk của bản production.

## Kiểm chứng quản lý tài khoản Admin

- Kiểm tra ASGI bằng dữ liệu mô phỏng cho hai route thêm và xóa, gồm từ chối khi thiếu phiên hoặc CSRF và giữ thông tin để thử lại khi tổng đài đã xóa nhưng PostgreSQL tạm lỗi.
- Frontend chạy lint, kiểm tra kiến trúc, kiểm tra 558 key bản dịch, 256 test và build. Bộ test backend hiện có đạt 159 ca. Chưa chạy thao tác xóa trên tổng đài và PostgreSQL của công ty.

## Kiểm chứng giao diện Việt, Anh và Hàn

- `npm run check:i18n` kiểm tra 543 key đồng bộ, tham số nội suy, cú pháp bản dịch, chuỗi trực tiếp trong template và việc đổi ngôn ngữ của thông báo đã tạo.
- ESLint, kiểm tra kiến trúc và Prettier trên các file frontend đã sửa đều đạt. Vitest đạt 256 ca trong 29 file, gồm đổi ngôn ngữ ở thanh đầu trang và trong lúc callback đang hiện lỗi. Build Vite thành công với `--configLoader native`.
- Backend đạt 159 ca với dữ liệu mô phỏng. Kiểm tra ASGI riêng xác nhận điều hướng callback HTML dùng mã lỗi để Web dịch, còn request JSON giữ mã HTTP và định dạng lỗi cũ.

## Kiểm chứng đợt triển khai Đa khu vực (V1 / V3) — 03/12/2026

Các lệnh dưới đây được chạy sau lượt sửa mã nguồn cuối cùng (môi trường Windows, dữ liệu SDK/Wazo/IdP/PostgreSQL được kiểm soát tại ranh giới test):

| Lệnh kiểm tra | Kết quả quan sát được |
| --- | --- |
| `npm --prefix frontend run check` | Đạt (exit 0) — gồm toàn bộ 4 bước bên dưới |
| ↳ `eslint src` | Đạt (exit 0), 0 lỗi / 0 cảnh báo |
| ↳ `node scripts/check-architecture.mjs` | Đạt (exit 0): `53 module Web`; không import thiếu, cycle, HTTP trong SFC, field `callState` lạ hay dấu vết pin/read cũ |
| ↳ `vitest run` | Đạt (exit 0): `29` file test, `255/255` test đạt (bao gồm `single-id.test.js` 18/18, `single-id-callback.test.js` 13/13, `admin-approval.test.js` 7/7) |
| ↳ `vite build` | Đạt (exit 0): `363 modules transformed` → đầu ra `frontend/dist` |
| `npm --prefix frontend run format:check` | Đạt (exit 0): `All matched files use Prettier code style!` |
| `node frontend/tests/group-ui-preview/build.mjs` | Đạt (exit 0): `58 modules transformed` → `.refactor-tmp/group-ui/generated` |
| `backend/.venv/Scripts/python.exe -X utf8 -m unittest discover -s backend/tests -p "test_*.py" -v` | Đạt (exit 0): `Ran 157 tests in 8.135s - OK` |
| `backend/.venv/Scripts/python.exe -m pip check` | Đạt (exit 0): `No broken requirements found.` |
| `git diff --check` | Đạt (exit 0), không lỗi khoảng trắng/CRLF |

Phạm vi đã chứng minh gồm: cấu hình `SiteConfig`/`SMARTCALL_SITES_JSON` cho `v1` (`10000–30000`) và `v3` (`30001–60000`), bảng `user_site_assignments`/`site_change_requests` và `purge_tenant_user_data()`, cô lập `Directory` & `call_groups` theo tenant của token, `find_email_across_sites` đa host, `deprovision_user_in_site` & `execute_site_change` (`migration_partial` + thử lại), API `/api/sites`, `/api/auth/site-change-request`, `/api/admin/site-changes*`, mở rộng `site` tùy chọn cho App `/api/register*`, luồng chọn site → TLS → SSO → `SITE_CHANGE_REQUIRED`, `smartcall_wazo_host` khi F5 reload, kiểm tra 4/5 chữ số động và 3 tab Admin. Chưa thử trực tiếp trên IdP, Wazo hoặc PostgreSQL thật (đặc biệt hành vi `DELETE /api/confd/1.1/users/{uuid}` và chặn gọi chéo `1xxxx` ↔ `3xxxx` ở tầng dialplan Wazo).

## Kiểm chứng đợt dọn mã và sửa lỗi — 02/12/2026

Các lệnh dưới đây được chạy sau lượt sửa mã nguồn cuối cùng (môi trường Windows, dữ liệu SDK/Wazo/IdP/PostgreSQL được kiểm soát tại ranh giới test):

| Lệnh kiểm tra | Kết quả quan sát được |
| --- | --- |
| `npm --prefix frontend run check` | Đạt (exit 0) — gồm toàn bộ 4 bước bên dưới |
| ↳ `eslint src` | Đạt (exit 0), 0 lỗi / 0 cảnh báo |
| ↳ `node scripts/check-architecture.mjs` | Đạt (exit 0): `51 module Web`; không import thiếu, cycle, HTTP trong SFC, field `callState` lạ hay dấu vết pin/read cũ |
| ↳ `vitest run` | Đạt (exit 0): `29` file test, `241/241` test đạt (bao gồm `calls-layout.test.js` 8/8 và `history-enrichment.test.js`) |
| ↳ `vite build` | Đạt (exit 0): `360 modules transformed` → đầu ra `frontend/dist` |
| `npm --prefix frontend run format:check` | Đạt (exit 0): `All matched files use Prettier code style!` |
| `node frontend/tests/group-ui-preview/build.mjs` | Đạt (exit 0): `58 modules transformed` → `.refactor-tmp/group-ui/generated` |
| `backend/.venv/Scripts/python.exe -m unittest discover -s backend/tests -p "test_*.py" -v` | Đạt (exit 0): `Ran 127 tests in 6.049s - OK` |
| `backend/.venv/Scripts/python.exe -m pip check` | Đạt (exit 0): `No broken requirements found.` |
| `git diff --check` | Đạt (exit 0), không lỗi khoảng trắng/CRLF |

Phạm vi đã chứng minh gồm: gỡ `idp-logout` (giữ `POST /api/auth/logout`), `X-CSRF-Token` non-ASCII trả `403`, đồng bộ `smartcall:register:` & `allow_reset=False` trên `GET /api/register/check-email`, `_release_lock_best_effort()`, `DISTINCT ON` + `_AsyncpgPoolLifecycle` trên PostgreSQL, gia cố cache & thu hồi token ngay trong `backend/directory.py` + truyền `allowed_email_domains` từ `backend/main.py`, làm giàu `(!email || !dept)` ở `ContactService`/`CallsView`, lịch sử 1 tháng + trạng thái lỗi + guard spinner + `app-toast`, DND chỉ hiển thị bận, `smartcall_client_id` dùng chung tab & chờ `logout()`, `rejectBusyIncomingCall`, `IncomingCallModal` dọn timer/chuông, gỡ `EventHub`/`main.css`/`callNotice`/`groupTitle`/`UiIcon` thừa và sửa `@keyframes`. Chưa thử trực tiếp trên IdP, Wazo hoặc PostgreSQL thật của môi trường triển khai.

26/11/2026. Tìm danh bạ chung cho Web và App. Lint, kiểm tra kiến trúc 55 module và build đạt. Vitest đạt 191 ca, 35 ca bỏ qua. Unittest backend đạt 55 ca, một ca bỏ qua. Ca kiểm tra dùng dữ liệu Wazo mô phỏng, gồm bỏ source, nguồn không được cấp quyền, máy lẻ khớp chính xác, mã có số 0 đầu, lọc bộ phận và truy vấn nhiều trang. Chưa thử với Wazo thật. Vite còn cảnh báo kích thước bundle.


Đợt xử lý tồn đọng sau `81de05f` đã chạy `npm run check`, `format:check` và toàn bộ unittest backend. Frontend đạt 180 ca, 35 ca cho tính năng đã gỡ được đánh dấu bỏ qua trong bộ test cục bộ. Backend đạt 48 ca, một suite chat cũ được bỏ qua. Các ca mới kiểm tra máy lẻ đổi chủ khi preview còn chờ, nhánh chính kết thúc sớm, quyền khác nhau trên cùng nguồn danh bạ, làm mới và lùi trang theo tổng số. Bộ test mô phỏng 3.000 liên hệ, còn phép đo 3.000 phiên đồng thời phải thực hiện trên môi trường thử được cấp quyền.

Cache danh bạ tách theo token và source trong từng worker. Quyền truy cập nguồn được đối chiếu khi đọc. Nếu Wazo thay đổi phạm vi của từng dòng nhưng nguồn vẫn cho đọc, bản đã tải có thể tồn tại tối đa theo TTL 120 giây. Cần thử ACL, sự kiện SIP sớm, Android, IdP, proxy và giới hạn tải trên môi trường công ty. Bản triển khai cần cập nhật cả FastAPI và frontend.

25/11/2026. Kiểm tra luồng danh bạ và nhóm gọi trên nhánh refactor với 3.000 liên hệ Wazo mô phỏng. Các ca mới ở backend/tests/test_directory_calls.py và frontend/tests/components/directory-page-contract.test.js, call-groups-flow.test.js. Bộ test chat lưu cục bộ từ các nhánh trước vẫn tham chiếu các module đã gỡ nên cần chọn test phù hợp với nhánh khi chạy Vitest hoặc unittest. [Các bước nghiệm thu trên Wazo công ty](KE_HOACH_DANH_BA_VA_NHOM_GOI.md).

> Các kết quả bên dưới được ghi theo từng mốc. Bộ kiểm thử frontend và backend cùng cấu hình Vitest hiện được giữ cục bộ theo quy tắc Git ignore. Để chạy `npm test`, `npm run check` hoặc `unittest` trên một bản clone mới, cần có bộ test cục bộ tương ứng. Có thể chạy lint, kiểm tra kiến trúc và build riêng bằng các lệnh của dự án.

Cập nhật: 20/11/2026. Windows, Node 22.19.0. Đợt đồng bộ mới chỉ sửa D:/Project/Smart_Call_Web_Refactor; đối chiếu các bản sửa main đến 7485481. Bản gốc không thay đổi trong lượt này.

## Kết quả hiện hành

| Kiểm tra | Kết quả |
| --- | --- |
| npm run lint | Đạt, không lỗi |
| npm --prefix frontend run check:architecture | 52 module JS/Vue; không import thiếu/cycle, service không import giao diện/điểm lắp ghép, state/helper không import nghiệp vụ |
| npm test | 143/143 test, 14 file; không skip/cancel |
| npm run build | Đạt, 361 module được biến đổi; đầu ra frontend/dist |
| npm --prefix frontend run format:check | Đạt; toàn bộ source/test/script/config khớp Prettier |
| CSS màn hình gọi | 282 rule nguồn được đối chiếu sau tách, thiếu 0 rule |
| Catalog handbook | 53 link file source hợp lệ, đủ toàn bộ source hiện tại |
| Cây thư mục | 53 file, 20 thư mục dưới src, tối đa hai tầng; trước đó 44 thư mục |
| CallsView.vue | 976 dòng, bao gồm comment giải thích; UI đã được tách theo cụm |

Baseline đầu lượt là 103 test/10 file. Lượt này thêm 18 ca cho component mới, các lỗi F04–F08, credential/logger và hai tình huống gọi/nhánh nhóm. Bộ test chạy module thật và Vue thật; SDK/network/device/clock được kiểm soát tại ranh giới. Các ca UI mới kiểm tra cả cảnh báo template Vue. Không suy ra coverage 100%.

## Phạm vi hành vi đã kiểm tra

- Phiên: response/body cũ, login/validate timeout, SDK state/cleanup muộn, thu hồi và bỏ private view/KeepAlive.
- Gọi: điều kiện chặn, gọi chính mình, lookup chậm, SIP registration, kết nối/cleanup và lệnh nhận máy chờ ACK.
- Event: SIP ID của nhánh đang quản lý; accepted đến trước Promise; terminal event cũ; kết quả gọi cũ không tắt âm báo cuộc gọi mới.
- Nhóm: host/member/UUID, ADD_REQ cũ/mới, LEFT chỉ chính người phát, ID hội nghị, merge lỗi/thử lại, nhánh muộn và cleanup.
- UI mới: Dialer → View → service, nút điều khiển, tìm kiếm không dấu, phát đúng contact, modal loại peer/self/offline và bỏ lựa chọn không còn hợp lệ. Nhánh đã nghe không còn báo đang kết nối.
- Chat: command quản trị, proxy sendFailed/ID server, phòng đóng không tự mở lại bởi tin thường, tombstone ngoài trang gần nhất, chặn gửi tiếp, kết quả batch từng phần.
- Dữ liệu/media: schema danh bạ, refresh CDR đảo thứ tự, ghi âm start/stop lỗi/hủy, ObjectURL, player và mic đến muộn.
- Credential/log: giữ khoảng trắng mật khẩu, reset dùng login identifier, che token/password và serialize snapshot có vòng tham chiếu.

## Build và phạm vi chưa chứng minh

Chunk đầu vào khoảng 1.210 KB trước gzip, 329,49 KB sau gzip; Vite vẫn cảnh báo lớn hơn 500 KB. Không tăng ngưỡng để che cảnh báo và không khẳng định đợt tái cấu trúc đã tăng tốc.

Đối chiếu CSS xác nhận giữ selector/khai báo/điều kiện media và keyframe sau đổi namespace. Đợt này chưa kiểm thử hiển thị bằng trình duyệt thật ở mọi kích thước. Chưa đăng nhập Wazo, gọi Android, kiểm tra mic/codec/media hoặc IdP thật. Bản kiểm tra login trên trình duyệt trong lượt trước không được coi là xác minh toàn bộ UI vừa tách.

## Các giới hạn tích hợp

- Đóng phòng Chatd hiện là giao thức SmartCall, không phải API xóa phòng hoặc thu hồi membership. Backend/Wazo phải thực thi ACL thật.
- Search/phân trang tombstone và metadata admin phải được thử trên server triển khai. Không xác minh được trạng thái thì tạm ẩn nhóm có admin được xác nhận và thông báo.
- Envelope presence phải có UUID server. Legacy ADD_REQ chưa có nonce/chữ ký cho từng cuộc gọi.
- Conference event thiếu ID/call_id đáng tin bị bỏ qua; cần thử envelope thực tế và kết thúc nhánh SIP.
- SDK auth không có abort được dùng ở đây. Gate giữ khóa đến khi request/cleanup xong; treo hoặc cleanup lỗi cần chờ/tải lại.
- Backend/SSO chưa triển khai; không tự bịa giao thức hoặc API membership.

## Chạy lại

```powershell
npm run check
npm --prefix frontend run format:check
```

Trước khi dùng thay bản gốc, thử login/restore/revoke hai thiết bị; gọi/nhận/cúp; host/nhánh phụ; ghi âm và CDR; Chatd tombstone; thiết bị mic/loa và chứng chỉ trên tổng đài thật.

## Bổ sung khi gom service và giải thích code

Services có 6 nhóm auth/calls/audio/realtime/data/common, một cấp nhóm; index.js/createServices.js ở gốc. Toàn frontend vẫn 53 file với 20 thư mục con. Bộ 121 test được giữ nguyên, không thêm test chỉ để kiểm tra nội dung comment. Comment được kiểm chứng bằng đối chiếu AST và template/style với snapshot trước khi chú thích; kết quả cuối: 461/461 mục có giải thích, AST của 52 module không đổi, template/style không đổi; 121/121 test, lint, architecture, build và format:check đều đạt.

## Bổ sung đồng bộ lỗi từ main — 20/11/2026

Baseline trước lượt này: 121 test/12 file. Hiện tại: 143 test/14 file, thêm 22 ca cho host, merge/cleanup muộn, listener SDK thật, âm phím và badge/cache/Vue lifecycle. Các số 121 và kết quả comment/AST ở phần lịch sử phía trên thuộc lượt trước, không mô tả phạm vi thay đổi hành vi mới.

Đã chạy npm --prefix frontend run check (lint → architecture → test → build) thành công. Không tăng ngưỡng bundle hoặc tắt toàn bộ rule kiến trúc; chỉ cập nhật quy tắc cấm unread theo yêu cầu khôi phục badge. Chưa thử tổng đài, Android hoặc đo latency trên máy bị khựng. Xem [bảng thử](LATEST_FIXES_2026-11-20.md).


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


20/11/2026: thêm importer cấu hình từ mẫu, 16/16 backend test đạt. Các kiểm tra frontend 167 test/lint/build/format trước đó không đổi vì không sửa frontend. Kiểm tra .env nạp đủ trường IdP/Redis, không in secret. Còn thiếu credential cấp phát/tenant Wazo và có thể CA PEM theo môi trường.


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
