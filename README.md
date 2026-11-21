# T25 Tích hợp luồng đọc hiểu và chuẩn bị pilot

T25 ghép trình đọc và quiz T19, generation T21, lưu phiên T18, quy tắc T22 và giao diện T23 vào một FastAPI, một SQLite. Frontend dùng API phiên để lưu hỏi đáp, phản hồi, điểm quiz, trang đọc, mức hỗ trợ và chế độ thử nghiệm. Đề nghị đổi mức do backend quyết định; người dùng xác nhận trước khi mức thay đổi.

## Chạy local

Cần Python 3.10 trở lên và Node.js 24.

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
npm ci
Copy-Item .env.example .env
.venv\Scripts\python -m backend.server
```

Mở http://127.0.0.1:3000. Mặc định là `API_MODE=mock`, nhãn giao diện ghi rõ mô phỏng. Có ba PDF: mẫu HCI hai trang không có quiz, The Human tám câu quiz và Elementary Sorts bốn câu. Mã người tham gia được tạo trên trình duyệt; nhập lại mã trên cùng trình duyệt để mở lại phiên đã lưu. Giữ dữ liệu trình duyệt và file `DATABASE_PATH` để khôi phục phiên.

Để chạy Gemini thật, đặt key trong `.env`, giữ `.env.example` là mẫu không có key. Nếu đã có ZIP runtime T09.b/T16, chép `retrieval/data` và `retrieval/index` đúng cấu trúc. Có thể tự dựng index bằng hai PDF đã commit:

```powershell
.venv\Scripts\python scripts/prepare-pilot.py --build
.venv\Scripts\python scripts/prepare-pilot.py
```

`--build` gọi Gemini embeddings và dùng quota API; các lần gọi được cache để chạy tiếp khi gián đoạn. Không có `--build`, script chỉ kiểm tra key và runtime, không gọi AI. Khi kiểm tra đạt, đặt `API_MODE=rag` trong `.env`, rồi chạy lại backend. Cấu hình generation nằm ở `config/generation-m1.json`; dù tên file giữ từ T16, pipeline hỗ trợ cả M1/M2/M3. Model, timeout và retry lấy từ cấu hình T21. Upload, hỏi theo đoạn đã chọn và collection dùng pipeline T16/T17.

## Luồng trên giao diện

1. Chọn PDF, đặt câu hỏi, bấm citation để mở đúng trang và tô sáng đoạn nguồn. Câu thiếu căn cứ không có citation giả.
2. Làm quiz theo tài liệu/chủ đề, hoặc phản hồi Đã hiểu/Chưa hiểu. Tài liệu chưa có quiz vẫn dùng phản hồi để xét đề nghị.
3. Đọc lý do đề nghị. Đồng ý mới đổi mức; từ chối giữ mức hiện tại. Bật Giữ mức thì không hiện thêm đề nghị.
4. Chọn Baseline M1 để backend luôn sinh M1. Ô chọn mức bị khóa; sửa payload phía client cũng không vượt qua được quy tắc này.
5. Tải lại trang để khôi phục PDF, trang vật lý, mức, chế độ, lịch sử và điểm. Nhãn mức trên câu trả lời cũ vẫn là mức đã dùng khi sinh câu đó.
6. Dùng nút CSV hoặc JSONL để xuất log của người tham gia và phiên đang mở.

## Cách ghép và chống gửi trùng

`backend/pilot.py` quản lý các thao tác hỏi/quiz/feedback. Mỗi thao tác có `operation_id` được lưu ở trình duyệt trước khi gửi. Server chốt tài liệu, mức và chế độ từ phiên khi nhận thao tác; giữ kết quả trong `pilot_operations` rồi chiếu thành sự kiện T18. Feedback và quiz tạo thêm sự kiện đánh giá T22. Frontend không tự áp dụng `suggested_level` của API cũ.

Gửi lại cùng mã và cùng nội dung nhận lại kết quả đã lưu hoặc trạng thái đang xử lý; không gọi LLM thêm lần nữa. Dùng cùng mã với nội dung khác bị từ chối 409. `pilot_deliveries` ghi riêng từng lượt gửi. Kết quả về chậm được đối chiếu với trạng thái mới nhất trước khi cập nhật UI.

Khi tiến trình bị dừng lúc LLM đang xử lý, thao tác chưa có kết quả được đánh dấu `OPERATION_INTERRUPTED`; server không tự gọi lại LLM. Nếu đã có `result_ready`, khởi động lại chỉ thử lưu sự kiện, không sinh lại. Việc provider đã xử lý nhưng tiến trình dừng trước khi lưu kết quả có thể mất câu trả lời đó; cần tạo lượt mới có chủ đích sau khi kiểm tra. Chạy một worker cho bản pilot local, vì bước phục hồi startup coi các thao tác `running` là gián đoạn.

Log giữ user/session/query/event/operation IDs, thời điểm, chế độ, mức đã dùng, phiên bản pipeline/prompt và model cấu hình. Raw generation có model thực tế do provider trả về trong `data/rag-runtime`; tên `configured:` trong log phiên không thay thế thông tin model thực tế. CSV có xử lý giá trị bắt đầu bằng ký tự công thức; JSONL giữ dữ liệu nguyên gốc.

Các API `/questions`, `/quiz-attempts` cũ được giữ để tương thích. Frontend T25 gửi các thao tác qua `/pilot/.../operations` và đọc lịch sử theo phiên. `X-User-ID` là mã người tham gia local theo contract T18; tích hợp đăng nhập và đồng bộ phiên giữa nhiều thiết bị thuộc lớp xác thực của app chung.

## API và ví dụ tích hợp

Contract đầy đủ nằm ở `contracts/openapi.json` và Swagger `/docs`. Phần native của T18/T22/T25 được sinh từ Pydantic vào `contracts/pilot-openapi.json`; chạy `npm run contract:build` khi sửa model.

| Endpoint | Mục đích |
| --- | --- |
| `GET /api/v1/pilot/config` | Mode, phiên bản, policy và timeout thao tác |
| `POST /api/v1/sessions` | Tạo phiên với envelope T18 |
| `GET /api/v1/sessions/{id}` | Snapshot của đúng người tham gia |
| `POST /api/v1/sessions/{id}/events` | Trang đọc và mức chọn thủ công |
| `POST /api/v1/sessions/{id}/restore` | Khôi phục và ghi nhận lượt mở lại |
| `GET/POST /api/v1/sessions/{id}/adaptation` | Đọc/xác nhận/từ chối/giữ mức hoặc đổi chế độ |
| `POST /api/v1/pilot/sessions/{id}/operations` | Chạy hoặc nhận lại hỏi đáp, quiz, feedback |
| `GET /api/v1/pilot/operations/{operation_id}` | Poll cùng mã đến khi hoàn tất |
| `GET /api/v1/pilot/sessions/{id}/logs?format=csv` | Xuất log; đổi `csv` thành `jsonl` nếu cần |

Các route phiên/thao tác cần header `X-User-ID: participant-01`. Ví dụ gửi câu hỏi:

```json
{
  "operation_id": "question-001",
  "kind": "question",
  "payload": {"question": "Tri giác thị giác gồm hai giai đoạn nào?", "level": "M3"}
}
```

Server dùng mức của phiên, nên phiên M1 trả M1 dù payload ghi M3. HTTP 202 nghĩa là đang xử lý. Gửi lại cùng body hoặc poll; khi hoàn tất response có cấu trúc:

```json
{
  "operation_id": "question-001",
  "status": "completed",
  "kind": "question",
  "http_status": 201,
  "result": {"id": "query-id", "level": "M1", "status": "answered"},
  "session": {"session_id": "session-id", "current_level": "M1"},
  "adaptation": {"current_level": "M1", "pending_proposal": null}
}
```

Ví dụ rút gọn chỉ hiển thị trường chính; response thực có đầy đủ schema T16/T18/T22. Lỗi của thao tác đã hoàn tất nằm ở `http_status` và `result.error`; HTTP 200 của poll không đồng nghĩa câu hỏi thành công. Feedback dùng `kind=feedback`, payload `{"query_id":"query-id","understood":false}`. Quiz dùng `kind=quiz` cùng payload của `/quiz-attempts` T19. Ví dụ xác nhận và optimistic revision xem [contract T22](docs/t22/CONTRACT.md).

## Kiểm chứng và điều kiện pilot

```powershell
npm run check
npx playwright test
.venv\Scripts\python scripts/verify-t25-live.py --mode mock
.venv\Scripts\python scripts/verify-t25-live.py --mode rag
npx playwright test -c playwright.live.config.mjs
```

Hai lệnh cuối gọi Gemini thật và dùng quota. Runner HTTP dùng DB tạm, khởi động lại tiến trình và lưu request/response cùng log. Playwright thường dùng mock; cấu hình `playwright.live.config.mjs` bắt buộc RAG, không tự hạ xuống mock. Có thể dùng `--env-file <path>` cho runner Python và `T25_ENV_FILE=<path>` cho Playwright khi key nằm ngoài thư mục checkout.

Kết quả và các mục cần nhóm chốt nằm trong [checklist T25](docs/t25/CHECKLIST.md). Không dùng kết quả test doubles để xác nhận AI thật hoặc tự chuyển bank quiz từ `draft_pending_bao_answer_key_review` sang đã nghiệm thu. Ngưỡng hiện tại là policy T22: quiz dưới 60% tăng hỗ trợ, từ 80% giảm hỗ trợ; phản hồi chưa hiểu/đã hiểu tương ứng tăng/giảm một mức. Nhóm cần xác nhận các ngưỡng này trước pilot.

Các commit đầu vào: T19 `8fe7daf`, T23 `e05e797`, T21 `5569579`, T18/T22 `f2f32bd`. Hai merge T25 là `0c18da8` và `617d972`. Bàn giao trên nhánh `feat/t25-integrated-pilot`; kết quả live và trạng thái nghiệm thu được ghi kèm tag bàn giao.
