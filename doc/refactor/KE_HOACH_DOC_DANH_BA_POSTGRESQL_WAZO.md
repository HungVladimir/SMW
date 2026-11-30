# Kế hoạch đọc danh bạ SmartCall từ PostgreSQL Wazo

Ngày 30/11/2026. Mốc rà soát là `de8f95c` trên `codex/refactor-architecture`, kèm phần sửa local về mã nhân viên. Hợp đồng hiện tại nằm trong [tài liệu API Web và Android](../SMARTCALL_API_POSTMAN.md).

## Quy tắc đã chốt

Mỗi user trong danh bạ có đúng một máy lẻ. Mỗi máy lẻ thuộc đúng một user trong tenant. PostgreSQL Wazo cung cấp hồ sơ và số máy lẻ. SmartCall giữ chỉ mục `directory_employee_ids` theo tenant và UUID cho `employeeNumber` từ Single ID hoặc báo cáo CSV. Tên bộ phận lấy từ `description`.

## 1. Xác nhận truy vấn và phạm vi đọc

- [ ] Dùng truy vấn đã thử qua `userfeatures → user_line → linefeatures → line_extension → extensions`, lọc bằng `u.tenant_uuid`, trả UUID, tên, email, description và máy lẻ. Dùng JOIN trực tiếp theo quan hệ một người một số. Câu SQL không cần `DISTINCT ON`, xếp hạng cờ line chính hoặc chọn số dự phòng.
- [ ] Dùng 837 UUID và 837 dòng JOIN của tenant `lancompany` làm mốc đối chiếu tại thời điểm khảo sát. Kiểm tra kết quả SQL với nguồn Dird nội bộ bằng token user thường. Chốt bộ lọc công bố user theo dữ liệu thật, gồm ý nghĩa `commented` và tài khoản không được công bố nếu có. Giải thích mọi chênh lệch UUID hoặc số máy trước khi mở cho user.
- [ ] Tiếp tục xác thực token qua Wazo Auth, đối chiếu tenant và kiểm tra quyền đọc nguồn trước SQL. Nguồn nội bộ đã cấu hình dùng PostgreSQL khi bật chế độ mới. Nguồn hợp lệ khác đi qua Dird, nguồn bị từ chối đọc trả 403. Nếu client bỏ `source`, chọn cùng nguồn nội bộ mặc định ở cả hai chế độ. Giữ cách chọn nguồn hiện tại khi chưa cấu hình nguồn nội bộ mới.

## 2. Thêm kết nối PostgreSQL vào backend

- [ ] Tạo `backend/wazo_directory_db.py` cho pool bất đồng bộ và truy vấn cố định. Kiểm tra driver trên Python 3.14.7 và môi trường triển khai, cập nhật requirements và lockfile, mở/đóng pool theo lifespan trong `backend/main.py`.
- [ ] Thêm cấu hình trong `backend/config.py` và `backend/.env.example`. Dùng `SMARTCALL_DIRECTORY_SOURCE=dird|postgres`, mặc định `dird`. Cấp thông tin kết nối thật qua môi trường chạy hoặc kho bí mật vì `backend/.env` đang được Git theo dõi. Dùng quyền SELECT giới hạn, phiên chỉ đọc, TLS theo cấu hình hạ tầng, timeout và giới hạn pool tính theo tổng số worker. Truyền tenant và các giá trị truy vấn bằng tham số.
- [ ] Token không hợp lệ trả 401, token sai tenant hoặc thiếu quyền nguồn trả 403, DB mất kết nối hoặc timeout trả 503 trên các API cần SQL. Tenant trống trả JSON 200 với danh sách rỗng. Thử cả trường hợp DB tắt trước khi backend khởi động để `/api/health` và các route độc lập vẫn phục vụ.

## 3. Chuyển tìm liên hệ và bộ phận

- [ ] Chuyển `GET /api/directory/contacts` và `GET /api/directory/departments` cùng đợt. Bản đầu lấy tập danh bạ của tenant khi tạo hoặc làm mới snapshot nguồn và dùng lại `normalize()`, `search_page()`, `search_contacts()` ở `backend/directory.py`. Tái sử dụng snapshot trong thời hạn cache để mỗi lần gõ không tải lại toàn bộ tenant. Kiểm tra quyền nguồn trước khi phục vụ từ cache và giữ metadata phản ánh đúng thời điểm đọc.
- [ ] Gắn `employee_id` trước khi lọc, xếp hạng và cắt trang. Giữ số 0 đầu, tìm theo tên có dấu hoặc không dấu, email có hoặc thiếu hậu tố, bộ phận và máy lẻ. `field=extension` khớp chính xác 4 hoặc 5 chữ số theo hợp đồng hiện tại. Tìm chung vẫn hỗ trợ khớp một phần.
- [ ] Giữ `items/total/offset` khi không gửi `field`, `items/limited` khi tìm theo trường và trả toàn bộ bộ phận cho `field=department`. Danh sách bộ phận gộp tên chuẩn hóa tương đương như `A part` và `A Part`, giữ tên hiển thị và dùng `has_unassigned` với bộ lọc `__unassigned__`. Giữ `notice`, `fetched_at` và `refresh_state`.
- [ ] Với `presence=online|offline`, đợt đầu dùng luồng Dird/Chatd hiện có. Xác nhận tổng số và phân trang được tính sau khi lọc trạng thái.
- [ ] Kiểm tra ID và source của các thẻ tìm được từ SQL trước khi dùng thao tác thêm hoặc bỏ Yêu thích. Dùng định danh Dird đã xác minh. Nếu chưa chứng minh được ánh xạ từ SQL, tra bản ghi Dird lúc bấm sao. Thử thêm sao từ kết quả tìm kiếm, mở Yêu thích rồi bỏ sao.

## 4. Chuyển tra thành viên theo UUID

- [ ] `GET /api/directory/members` tra theo lô UUID trong tenant. Giữ Dird cho `entry_ids`. Khi request chứa cả hai loại, gộp theo UUID và bảo toàn ID/source của bản ghi Dird để Web ghép đúng mục Yêu thích. UUID ngoài tenant hoặc đã xóa không được trả về.
- [ ] Hỗ trợ `/members` bỏ `source` khi chỉ gửi `ids` ở cả PostgreSQL và Dird. Với `entry_ids`, giữ source Dird tương ứng. Sau khi backend hỗ trợ cả hai chế độ, cập nhật `hydrateContactsByUuid()` và các nơi chọn nguồn trong `contactService.js`. Giữ tương thích với Android đang gửi source.
- [ ] Kiểm tra người vừa tìm từ SQL có thể gọi từ Web và Android. Dird tiếp tục xác minh máy lẻ và UUID trước khi gọi. Chatd tiếp tục xác minh trạng thái mới. Thử nhóm đã lưu, mục Yêu thích thiếu số và trường hợp chọn thành viên ngoài trang tìm hiện tại.

## 5. Đo tải, nghiệm thu và chuyển nguồn

- [ ] Chạy unittest backend, lint, kiểm tra kiến trúc, Vitest và build theo `doc/refactor/VERIFICATION.md`. Chạy câu SQL thật trong môi trường có cùng schema. Đối chiếu API bằng token thường trên `lancompany`. Thử tên tiếng Việt có/không dấu, tên bộ phận tiếng Hàn, mã có số 0 đầu, bộ phận trống, 401/403/503 và tenant rỗng.
- [ ] Đo p95, số query, số dòng PostgreSQL trả, thời gian chờ pool và tải DB trong ba trường hợp Dird có cache, Dird dựng lại snapshot và PostgreSQL. Chuyển thêm bộ lọc xuống SQL nếu kết quả đo cho thấy cần thiết. Thử Postman, Android hiện tại và Web mới với cả `postgres` và `dird` trước khi bật cho tenant chính.
- [ ] Dải `10000–30000` đã xác nhận thuộc tenant `e3e…`. Nếu chọn tenant `cd12…`, xác nhận context, `user_ranges` và SIP templates của đúng tenant qua Confd trước khi seed. Đặt dải backend `SMARTCALL_WAZO_EXTENSION_MIN=10000`, `SMARTCALL_WAZO_EXTENSION_MAX=30000` và build Web với `VITE_DIRECTORY_EXTENSION_DIGITS=5`.
- [ ] Tạo vài user thử qua API Wazo. Nạp mã nhân viên từ báo cáo vào đúng SQLite backend, rồi thử đăng nhập, tìm số 5 chữ số, tìm mã nhân viên, xem bộ phận và gọi. Sau khi đạt mới seed cả lô và bật PostgreSQL cho tenant đích. Khi cần quay lại, đổi nguồn về `dird` và nạp lại cấu hình backend theo cách triển khai đang dùng.
- [ ] Cập nhật tài liệu API, tiến độ refactor và hướng dẫn frontend khi triển khai thay đổi.

## Pha sau

Đánh giá phần đọc của `check-email`, kho số khi cấp tài khoản và xác minh máy lẻ trước khi gọi dựa trên số liệu thực tế. Việc tạo và cập nhật tài khoản, SIP, xác thực, cấp token, presence, gọi, lịch sử và Yêu thích tiếp tục dùng API của các dịch vụ đang sở hữu chức năng đó.
