# Contract T18 v1 và điểm nối T25

Nguồn định nghĩa: [models.py](../../reading_sessions/models.py). Bản máy đọc: [OpenAPI](../../contracts/t18/openapi.json), [JSON Schema](../../contracts/t18/schemas.json). Mẫu đầy đủ: [session-flow.json](../../contracts/t18/examples/session-flow.json).

## API

Tất cả request cần `X-User-ID`. Có thể gửi `X-Request-ID`; nếu bỏ trống server tạo mã mới. POST dùng JSON, tối đa **256 KiB**. IDs dùng chữ/số và các ký tự `._:-`, tối đa 128 ký tự. Khuyến nghị UUID cho session/event/request IDs.

| Method | Đường dẫn | Nội dung |
| --- | --- | --- |
| POST | `/api/v1/sessions` | Tạo phiên; 201 cho lần đầu, 200 khi replay |
| GET | `/api/v1/sessions?limit=50&offset=0` | Liệt kê phiên của người dùng; limit tối đa 100 |
| GET | `/api/v1/sessions/{session_id}` | Snapshot đầy đủ, không phát sinh sự kiện |
| POST | `/api/v1/sessions/{session_id}/events` | Ghi một sự kiện và cập nhật dữ liệu trong một giao dịch |
| POST | `/api/v1/sessions/{session_id}/restore` | Ghi nhận mở lại phiên; trả `receipt` và `session` |
| GET | `/api/v1/session-logs?format=jsonl` | Xuất toàn bộ log của người dùng; format `jsonl` hoặc `csv` |
| GET | `/api/v1/session-logs?format=csv&session_id=...` | Xuất log của một phiên thuộc người dùng |

`GET session` và `restore` trả toàn bộ lịch sử theo thứ tự ghi nhận; không có giới hạn 50 câu. Snapshot lớn cần được cân nhắc phân trang khi phát triển ở quy mô lớn hơn.

## Envelope và sự kiện

Mỗi envelope có `event_id`, `occurred_at`, `versions`. `occurred_at` phải có timezone; server chuẩn hóa thành UTC với millisecond. `recorded_at` được server tạo. Dùng `sequence` để đối chiếu thứ tự ghi log; không dùng đồng hồ client để tự ghi đè trạng thái.

`versions` gồm `contract: "t18.v1"`, `app` bắt buộc, `pipeline/model/prompt` có thể null với sự kiện không phải response RAG. Response RAG yêu cầu đủ cả ba trường phiên bản generation. Đây là snapshot do phía tích hợp cung cấp, không phải kết quả tự nhận diện của T18.

Tạo phiên gửi envelope cộng `session_id`, `document_id`, `experimental_mode` và tùy chọn `page_number` (mặc định 1), `current_level` (mặc định M1). Khôi phục gửi envelope. Tạo/khôi phục tự ghi loại sự kiện `session.created`/`session.restored`.

Ghi sự kiện gửi `{ "expected_revision": 1, "event": { ...envelope, "event_type": "...", "payload": {...} } }`.

| event_type | payload |
| --- | --- |
| `reading.progress` | `document_id`, `page_number` |
| `level.changed` | `level`: M1/M2/M3; chỉ gửi sau lựa chọn/xác nhận của người dùng |
| `experiment.changed` | `experimental_mode`: tên nhánh thử nghiệm; độc lập với mock/rag |
| `query.completed` | `experimental_mode` tại lúc gửi câu hỏi, nguyên `request` và `response` theo schema T16 |
| `query.failed` | `query_id`, `experimental_mode` tại lúc gửi câu hỏi, `request`, `http_status`, `error` |
| `feedback.submitted` | `feedback_id`, `query_id`, `understood` boolean, `suggested_level` tùy chọn |
| `quiz.completed` | `result` nguyên bản theo `QuizAttemptResult` của T11 |

Feedback và kết quả quiz chỉ được ghi một lần cho cùng ID nghiệp vụ. Muốn ghi lại một hành động feedback thực sự mới, dùng `feedback_id` và `event_id` mới. `quiz.result.id` là ID lần làm quiz, không dùng ID này cho lần làm khác.

`query_id` của câu trả lời thành công bằng `response.id` của T16. `generation_id` giữ trong nguyên response. Lỗi pipeline T16 cung cấp query ID trong `error.details`; adapter lấy mã đó. Nếu lỗi trước pipeline không có ID, caller phải cung cấp `fallback_query_id` để tương quan; nên dùng dạng `client:<UUID>`.

T18 giữ nguyên `scope`, `document_ids`, `selected_text`, citation và trường `document_id: null` của câu hỏi collection. Tài liệu đang đọc nằm ở session; không lấy citation hoặc tài liệu đầu tiên của collection để tự đổi tài liệu đang đọc.

## Mở lại phiên

T25 lưu bền vững `user_id`/`session_id`, sau đó gọi `POST restore`. Dùng `session.document`, `page_number`, `current_level`, `experimental_mode`, `queries`, `feedback`, `quizzes` để phục hồi giao diện. Tài liệu được tham chiếu bằng ID ổn định và SHA-256 từ T06/T16.

Restore chỉ đọc trạng thái và ghi sự kiện mở lại, không tăng revision của trạng thái. `GET session` không ghi log. Nếu retry một yêu cầu restore, receipt đánh dấu replay nhưng snapshot luôn là trạng thái hiện đang được lưu.

## Gửi lại và xung đột

- Khi timeout/mất mạng, giữ nguyên `event_id`, timestamp, versions và payload. Không sinh lại event ID cho cùng thao tác.
- `receipt` có `revision`, `replayed`, `attempt_id`, `attempt_number`, `request_id`. Mỗi lần nhận request đều có attempt riêng, ngay cả khi request ID được tái sử dụng.
- `409 EVENT_ID_CONFLICT`: ID đã dùng với nội dung khác; không sửa nội dung cũ rồi dùng lại ID.
- `409 REVISION_CONFLICT`: có thao tác khác đã thay đổi phiên. Đọc lại snapshot, quyết định bỏ thao tác cũ hay áp dụng một thay đổi mới. Không tự tăng revision để ghi lại tiến độ lỗi thời.
- Khi cùng một sự kiện đã thành công nhưng phản hồi bị mất, server trả replay trước bước kiểm tra revision cũ.
- `404 SESSION_NOT_FOUND`: phiên không thuộc user hiện tại hoặc không tồn tại.
- `409 DOCUMENT_NOT_READY` / `422 PAGE_OUT_OF_RANGE`: cần kiểm tra tài liệu/trang qua T06/T16.

Adapter Python trong `reading_sessions.adapters` tạo sự kiện từ kết quả T16/T11. Adapter không gọi mô hình, không tự gửi request và không tự đổi mức. T25 chịu trách nhiệm giữ hàng đợi sự kiện cho tới khi có receipt; việc lưu T16 và lưu T18 là hai thao tác riêng.

## Log

Mỗi dòng CSV hoặc JSONL có `record_type` là `event` hoặc `request`. Sự kiện chứa payload và snapshot phiên bản; dòng request chứa attempt/request IDs, số lần gửi, `outcome` (`applied`, `replayed`, `rejected`), HTTP status và mã lỗi nếu có. `sequence` độc lập trong mỗi loại bản ghi. Export xuất nhóm event trước, nhóm request sau, mỗi nhóm theo sequence.

`payload_json` và `versions_json` là chuỗi JSON trong cả hai định dạng để giữ cùng cấu trúc cột. CSV bảo vệ ô bắt đầu bằng ký tự công thức bằng dấu nháy đơn; JSONL giữ nguyên giá trị. Nội dung Unicode được lưu UTF-8.

Header `X-User-ID` phục vụ phân tách dữ liệu, chưa xác thực người gửi. Khi nối app, T08/T25 thay nguồn danh tính này bằng session/auth context đáng tin cậy; không tin trực tiếp giá trị do người dùng tùy ý nhập.

## Phần mở rộng T22

Module 1.1.0 bổ sung ba sự kiện `adaptation.evaluated`, `adaptation.decided`, `adaptation.settings_changed`, cùng API trạng thái thích ứng. Log event có thêm cột `adaptation_result_json` để giữ kết quả và phiên bản quy tắc. Chi tiết và ví dụ tích hợp được bàn giao trong contract T22. [Contract T22](../t22/CONTRACT.md)
