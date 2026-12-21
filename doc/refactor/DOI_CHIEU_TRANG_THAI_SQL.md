# Đối chiếu số người trực tuyến và ngoại tuyến bằng DBeaver

Admin đọc trạng thái hiện tại từ Wazo Chatd qua `GET /api/chatd/1.0/users/presences`. PostgreSQL cung cấp danh sách máy lẻ và tenant. Chạy trực tiếp trên PostgreSQL chỉ kiểm tra được trạng thái hiện tại nếu triển khai có lưu trạng thái đó vào nguồn dữ liệu có thể truy vấn. Có thể dùng câu dưới đây để đối chiếu cùng quy tắc Admin bằng ảnh chụp JSON của Chatd và bảng danh bạ của PostgreSQL.

1. Lấy phản hồi Chatd bằng quyền đọc đã được cấp cho tenant cần kiểm tra. Nếu đã chia lô UUID, ghép các mục `items` vào cùng một mảng JSON trước khi dán. Dữ liệu phải thuộc đúng tenant và cùng một lượt lấy trạng thái.
2. Thay `{"items": []}` trong khối `$chatd$` bằng nội dung phản hồi. Khi DBeaver hỏi `tenant_uuid`, nhập UUID tenant cần kiểm tra.
3. Chạy truy vấn. `unknown` là các tài khoản thiếu tín hiệu hoặc chưa đọc được trạng thái. Giữ cột này khi đối chiếu để tránh cộng nhầm vào ngoại tuyến.

```sql
WITH input AS (
    SELECT CAST(:tenant_uuid AS text) AS tenant_uuid,
           $chatd${"items": []}$chatd$::jsonb->'items' AS items
), contacts AS (
    SELECT DISTINCT u.uuid::text AS uuid
    FROM public.userfeatures AS u
    JOIN public.user_line AS ul ON ul.user_id = u.id
    JOIN public.linefeatures AS l ON l.id = ul.line_id AND l.commented = 0
    JOIN public.line_extension AS le ON le.line_id = l.id
    JOIN public.extensions AS e ON e.id = le.extension_id
        AND e.commented = 0 AND BTRIM(e.exten) <> ''
    JOIN input ON u.tenant_uuid::text = input.tenant_uuid
    WHERE u.commented = 0 AND u.uuid IS NOT NULL
), presence AS (
    SELECT COALESCE(record->>'uuid', record->>'user_uuid') AS uuid, record
    FROM input
    CROSS JOIN LATERAL jsonb_array_elements(
        CASE WHEN jsonb_typeof(items) = 'array' THEN items ELSE '[]'::jsonb END
    ) AS records(record)
    UNION ALL
    SELECT uuid, record
    FROM input
    CROSS JOIN LATERAL jsonb_each(
        CASE WHEN jsonb_typeof(items) = 'object' THEN items ELSE '{}'::jsonb END
    ) AS records(uuid, record)
), states AS (
    SELECT contacts.uuid,
        CASE
            WHEN lines.online THEN 'online'
            WHEN lines.offline THEN 'offline'
            WHEN record->>'line_state' IN ('available','talking','holding','ringing','progressing') THEN 'online'
            WHEN record->>'line_state' IN ('offline','unavailable') THEN 'offline'
            WHEN record->'connected' = 'true'::jsonb THEN 'online'
            WHEN record->'connected' = 'false'::jsonb THEN 'offline'
            ELSE 'unknown'
        END AS state
    FROM contacts
    LEFT JOIN presence USING (uuid)
    CROSS JOIN LATERAL (
        SELECT bool_or(line->>'state' IN ('available','talking','holding','ringing','progressing')) AS online,
               bool_or(line->>'state' IN ('offline','unavailable')) AS offline
        FROM jsonb_array_elements(
            CASE WHEN jsonb_typeof(record->'lines') = 'array' THEN record->'lines' ELSE '[]'::jsonb END
        ) AS records(line)
    ) AS lines
)
SELECT COUNT(DISTINCT uuid) FILTER (WHERE state = 'online') AS online,
       COUNT(DISTINCT uuid) FILTER (WHERE state = 'offline') AS offline,
       COUNT(DISTINCT uuid) FILTER (WHERE state = 'unknown') AS unknown
FROM states;
```

Kiểm tra có nguồn trạng thái PJSIP Realtime trong PostgreSQL hay không bằng truy vấn sau. Có tên bảng chưa đủ để kết luận Asterisk đang ghi trạng thái vào đó. Kiểm tra thêm nguồn `contact` trong `sorcery.conf` và kết nối tương ứng trong `extconfig.conf`. Một đăng ký SIP còn hạn cũng có thể khác trạng thái kết nối Chatd.

```sql
SELECT table_schema, table_name, column_name, data_type
FROM information_schema.columns
WHERE table_name IN ('ps_contacts', 'ps_aors', 'ps_endpoints', 'endpoint_sip')
ORDER BY table_schema, table_name, ordinal_position;
```

[Cấu hình PJSIP Realtime của Asterisk](https://docs.asterisk.org/Configuration/Channel-Drivers/SIP/Configuring-res_pjsip/Setting-up-PJSIP-Realtime/)
