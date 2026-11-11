# Báo cáo T18 — Lưu và khôi phục phiên đọc, lịch sử và log

Ngày thực hiện: **09/11/2026**. Phiên bản module: **1.0.0**. Contract: **t18.v1**.

Kiểm chứng lại ngày **11/11/2026** sau khi cập nhật T16 vào thư mục dự án. Kết quả gồm **41/41** kiểm thử backend/upload/phiên đọc và **11/11** kiểm tra tích hợp T16/T11 đạt. Snapshot trước và sau khởi động lại giống nhau hoàn toàn.

## 1. Kết quả bàn giao

Đã triển khai module độc lập `reading_sessions` bằng **FastAPI + SQLite**. Module lưu tiến độ đọc, lịch sử hỏi đáp, feedback, kết quả quiz, mức hỗ trợ và chế độ thử nghiệm; cung cấp API khôi phục phiên và xuất log CSV/JSONL.

Kết quả kiểm chứng: **41/41 kiểm thử Python đạt**, gồm 19 kiểm thử backend/upload hiện có và 22 kiểm thử mới của T18; **11/11 kiểm tra tích hợp với mã T16/T11 đạt**. Không có kiểm thử bị bỏ qua. OpenAPI của T18 và contract API hiện có đều được kiểm tra khớp nguồn định nghĩa.

Phạm vi hoàn thành là module và giao diện tích hợp. Việc nối thao tác trên giao diện đọc của app chung thuộc **T25**, đúng phạm vi giao việc.

## 2. Đối chiếu yêu cầu

| Yêu cầu | Kết quả | Bằng chứng |
| --- | --- | --- |
| Lưu và khôi phục tài liệu, trang | Lưu `document_id`, trang vật lý bắt đầu từ 1; trả lại metadata và trạng thái tài liệu | Kiểm thử upload PDF, chuyển sang trang 2, đóng/mở ứng dụng |
| Lịch sử hỏi đáp | Lưu nguyên request, response, citation, query ID, generation ID và lỗi | 6 lượt hỏi trong kịch bản T16; kiểm thử riêng lịch sử 55 câu |
| Feedback | Gắn feedback với query trong đúng phiên; lưu mức đề xuất | Kết quả API feedback T16 được chuyển thành sự kiện T18 |
| Kết quả quiz | Lưu nguyên kết quả T11, đáp án, điểm và attempt ID; kiểm tra điểm nhất quán | Gọi API chấm quiz T11 thực tế bằng bộ câu hỏi mẫu |
| Mức hỗ trợ | Tách `current_level` của phiên, `requested_level` và `answer_level` của câu hỏi | Đổi phiên sang M2/M3 không sửa mức của câu trả lời cũ |
| Chế độ thử nghiệm | Lưu trạng thái phiên và chế độ tại lúc gửi câu hỏi | Kiểm thử đổi chế độ khi câu trả lời còn đang chờ |
| IDs, thời điểm, phiên bản | Lưu user/session/query/event/request/attempt IDs; thời gian phát sinh và ghi nhận; app/pipeline/model/prompt/contract | JSONL/CSV mẫu và schema |
| Phân biệt gửi lại do lỗi mạng | Cùng `event_id` không tạo sự kiện hoặc bản ghi nghiệp vụ mới; mỗi lần gửi có audit riêng | 8 lần gửi đồng thời; mô phỏng mất phản hồi rồi gửi lại |
| Xuất CSV/JSONL | Xuất theo người dùng, có thể lọc phiên; gồm sự kiện và các lần gửi | [logs.csv](t18/evidence/logs.csv), [logs.jsonl](t18/evidence/logs.jsonl) |
| Có kết quả kiểm thử mở lại phiên | Snapshot trước/sau khởi động lại bằng nhau; có kiểm thử đọc bằng tiến trình Python khác | [before-restart.json](t18/evidence/before-restart.json), [after-restart.json](t18/evidence/after-restart.json) |

## 3. Các thành phần đã tạo

| Thành phần | Đường dẫn |
| --- | --- |
| Ứng dụng FastAPI độc lập | `reading_sessions/api.py`, `reading_sessions/__main__.py` |
| Kho lưu phiên, giao dịch và xuất log | `reading_sessions/store.py` |
| Kiểu dữ liệu và validation | `reading_sessions/models.py` |
| Chuyển kết quả T16/T11 thành sự kiện | `reading_sessions/adapters.py` |
| Migration riêng của T18 | `reading_sessions/migrations/001_sessions.sql` |
| OpenAPI, JSON Schema | `contracts/t18/openapi.json`, `contracts/t18/schemas.json` |
| Mẫu sự kiện có cả lượt gửi lại | `contracts/t18/examples/session-flow.json` |
| Schema đầu vào đã ghim phiên bản | `contracts/t18/upstream/` |
| Kiểm thử T18 | `tests/test_sessions.py` |
| Công cụ tạo báo cáo kiểm thử | `scripts/verify-t18.py`, `scripts/verify-t18-integration.py` |
| Hướng dẫn contract và bàn giao T25 | [t18/CONTRACT.md](t18/CONTRACT.md) |
| Kịch bản thảo luận và các điểm cần nhóm xác nhận | [t18/KICH-BAN-THAO-LUAN.md](t18/KICH-BAN-THAO-LUAN.md) |

`requirements.txt` hiện khai báo `pydantic>=2.12,<3`, đáp ứng dependency Pydantic 2 của T18 và T16.

## 4. Cách lưu trữ và xử lý gửi lại

SQLite có các bảng `reading_sessions`, `reading_queries`, `reading_feedback`, `reading_quizzes`, `reading_events` và `reading_requests`. Migration T18 được theo dõi bằng bảng `t18_migrations`; T03/T06 tiếp tục quản lý migration hiện có.

Mỗi thao tác hợp lệ cập nhật dữ liệu nghiệp vụ, ghi sự kiện và ghi lần gửi trong cùng giao dịch. `BEGIN IMMEDIATE` phối hợp các writer, còn snapshot/export dùng giao dịch đọc để các phần dữ liệu nhất quán. Lỗi nghiệp vụ được ghi vào audit nhưng không thay đổi trạng thái phiên. Lỗi ghi DB làm giao dịch rollback; kiểm thử đã mô phỏng lỗi giữa bước ghi sự kiện và bước ghi câu hỏi.

Client giữ nguyên `event_id` và nội dung khi gửi lại. Server so sánh dấu vân tay nội dung, trả `replayed: true` cho bản gửi lại giống nhau. Tái sử dụng ID với nội dung khác trả `409 EVENT_ID_CONFLICT`. `attempt_id` luôn mới cho từng lần server nhận request, kể cả khi client gửi lại cùng `X-Request-ID`.

`expected_revision` chống request đến muộn hoặc tab cũ ghi đè trạng thái mới. Bản gửi lại của sự kiện đã thành công được nhận diện trước khi kiểm tra revision, nên không áp dụng lại tiến độ hoặc mức cũ. Một sự kiện mới dùng revision cũ nhận `409 REVISION_CONFLICT`.

Lịch sử cũ trong các bảng T03 không có user/session ID được giữ nguyên, không tự gán cho một người dùng bất kỳ. Lịch sử mới của T18 không bị giới hạn ở 50 câu.

## 5. Kết quả kiểm thử

### 5.1. Kiểm thử backend và module

**41/41 đạt**, không lỗi, không bỏ qua. Chi tiết: [unittest.json](t18/evidence/unittest.json), [unittest.txt](t18/evidence/unittest.txt).

`scripts/verify-t18.py` chạy ba bộ `test_backend.py`, `test_uploads.py`, `test_sessions.py` và ghi danh sách vào trường `test_files` của báo cáo. Kiểm thử pipeline T16/T11 dùng `scripts/verify-t18-integration.py` với bộ PDF/index tạo tạm và dependency đã ghim hash. Cách chạy này hoạt động trên checkout vừa pull T16.

Các ca mới kiểm tra khôi phục đủ tài liệu/trang/hỏi đáp/feedback/quiz/mức/chế độ; tiến trình mới đọc lại DB; mất phản hồi và retry; retry sau khi đã đổi mức; xung đột ID/revision; gửi đồng thời; cách ly người dùng và phiên; lịch sử 55 câu; payload sai; điểm quiz sai; lỗi T16; collection có `document_id: null`; Unicode trong CSV; phiên bản sinh câu trả lời; trạng thái tài liệu thất bại; sự kiện mẫu; rollback; xuất log khi luồng đọc chuyển worker thread; giữ nguyên metadata tài liệu/nguồn đã được T16 xử lý khi khởi động lại T18.

Môi trường đã chạy: Python **3.12.10**, SQLite **3.49.1**, FastAPI **0.161.1**, Pydantic **2.14.1**. Phiên bản đầy đủ nằm trong JSON kết quả.

### 5.2. Tích hợp với T16/T11

Nguồn kiểm thử là bản mã có sẵn trong checkout Git cục bộ:

- T16: commit `6dc879014a4e0014884eccd53251cc4a131d08c0` trên `origin/feat/t16-qa-pipeline`.
- T11: commit `8ca1b016851994312bd17972a6617f1d3a173438` trên `origin/t11-quiz-module`.
- T13: wheel `reading-assistant-generation` phiên bản `0.1.0` do T16 bàn giao.

Mã API T16, pipeline, xử lý PDF, chỉ mục truy xuất, validation generation T13 và API quiz T11 đều được chạy. Hai phần embedding và HTTP gọi mô hình dùng test double; bộ kiểm thử không cần API key và chặn kết nối mạng. Các API được gọi qua FastAPI TestClient, không phải bài kiểm thử trình duyệt hay provider trực tuyến.

**11/11 kiểm tra đạt**: hỏi M1 có citation đúng; retry T18 không gọi lại generation; feedback và đổi mức; thiếu căn cứ; hỏi collection; lỗi provider 503; M2 chưa được T16 hỗ trợ; upload → xử lý → index → hỏi; kết quả quiz T11; đóng/mở ứng dụng; xuất log.

Phiên sau mở lại giữ đúng PDF vừa upload, trang **2**, mức phiên **M2**, chế độ **adaptive**, **6 lượt hỏi** gồm cả lỗi, **1 feedback**, **1 kết quả quiz**. Câu trả lời đầu tiên vẫn giữ mức sinh **M1**. Hai snapshot trước/sau giống nhau hoàn toàn. Log có **12 sự kiện** và **13 lần gửi**, trong đó có một lượt gửi lại được nhận diện.

Bằng chứng: [integration.json](t18/evidence/integration.json), [t16-exchanges.json](t18/evidence/t16-exchanges.json). Hash của đầu vào nằm trong `contracts/t18/upstream/manifest.json`.

## 6. Cách chạy

Từ thư mục gốc dự án, dùng môi trường Python đã cài `requirements-dev.txt`:

```powershell
.venv\Scripts\python -m reading_sessions --port 3018
```

Mở `http://127.0.0.1:3018/docs`. Mặc định module dùng `data/t18.sqlite` với PDF mẫu để chạy độc lập. Khi thử cùng T06/T16, truyền **cùng đường dẫn DB** mà ứng dụng đó đang sử dụng:

```powershell
.venv\Scripts\python -m reading_sessions --database data/app.sqlite --port 3018
```

T18 không phục vụ file PDF; `document.pdf_url` trong snapshot thuộc dịch vụ tài liệu T06/T16. T25 cần dùng đúng base URL của dịch vụ đó.

Chạy lại kiểm thử và kiểm tra contract:

```powershell
.venv\Scripts\python scripts/verify-t18.py
.venv\Scripts\python scripts/build-t18-contracts.py --check
node scripts/generate-openapi.mjs --check
.venv\Scripts\python scripts/verify-t18-integration.py
```

Lệnh tích hợp mặc định dùng các bản nguồn đã chuẩn bị ở `tmp/t18-t16-source` và `tmp/t18-t11-source`. Trên máy khác, truyền `--t16-source` và `--t11-source` tới checkout đúng commit ở trên. T16 cần dependency `pypdf` của chính nhánh đó; wheel T13 được đọc từ `vendor/`. Script tự tạo PDF bundle/index kiểm thử trong thư mục tạm và kiểm tra hash nguồn trước khi chạy.

## 7. Quy ước và giới hạn khi bàn giao T25

1. **Contract sự kiện:** `t18.v1` là quy ước được bổ sung trong lần triển khai này vì chưa tìm thấy mẫu sự kiện chung. Nhóm dùng schema và mẫu đi kèm để đồng bộ với T25; không coi đây là mẫu đã được bàn giao từ trước.
2. **Danh tính:** `X-User-ID` là mã người dùng/tham gia thử nghiệm ổn định. Module lọc dữ liệu theo mã này; header chưa phải cơ chế xác thực. T08/T25 phải cung cấp danh tính đáng tin cậy khi nối vào app chung.
3. **Chế độ và phiên bản sinh:** phía gọi chụp chế độ thử nghiệm, phiên bản pipeline/model/prompt tại lúc gửi câu hỏi và đưa vào sự kiện. T18 giữ nguyên dữ liệu đó; không tự suy đoán phiên bản mô hình từ câu trả lời. Với response RAG, thiếu phiên bản pipeline/model/prompt bị từ chối.
4. **Retry:** chống ghi trùng áp dụng cho các thao tác gửi đến T18. T16 hiện chưa có idempotency cho chính việc gọi sinh câu trả lời. T25 cần giữ sự kiện trong hàng đợi bền vững và gửi lại cho T18; không gọi lại T16 chỉ vì mất phản hồi lưu log.
5. **Giao diện:** T25 cần giữ `user_id`, `session_id` và hàng đợi sự kiện qua reload; nối đổi trang/mức/chế độ, kết quả hỏi đáp/feedback/quiz với API T18, rồi dùng snapshot để phục hồi giao diện.
6. **Tài liệu lỗi:** snapshot giữ đúng tài liệu và trả `document_status`. Khi trạng thái thất bại, UI cần báo tài liệu chưa sẵn sàng và xử lý qua T06; T18 không tự chuyển sang tài liệu khác. Kiểm tra file PDF thực tế vẫn thuộc dịch vụ tài liệu.
7. **Phạm vi log:** sự kiện có envelope hợp lệ và lỗi nghiệp vụ được audit. Request sai cú pháp, sai kiểu envelope, vượt giới hạn body hoặc không xác định được người dùng không được tạo thành sự kiện học tập. Khi DB không ghi được, giao dịch rollback và request không được xác nhận thành công.
8. **Mức kiểm chứng:** chưa chạy provider trực tuyến, kiểm thử tải lớn hoặc phục hồi giao diện trình duyệt. T16 RAG đang hỗ trợ M1; T18 lưu được M1/M2/M3 và không tạo thêm khả năng generation M2/M3 cho T16.
