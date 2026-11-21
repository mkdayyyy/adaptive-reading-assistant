# T19 — Bản nền FastAPI hợp nhất: trình đọc T10 + quiz T11 + RAG M1 T16

Một ứng dụng FastAPI duy nhất, một file SQLite, một `contracts/openapi.json`. Nền là T16 (upload PDF, RAG M1, trình đọc có dẫn nguồn và bôi đen T10). Quiz T11 được đưa vào cùng app thay cho kiến trúc cũ "Node proxy + FastAPI quiz riêng" (không còn `QUIZ_API_URL`, `backend/*.mjs` hay tiến trình thứ hai).

## Luồng T19 và cách chạy

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
npm ci
Copy-Item .env.example .env
.venv\Scripts\python -m backend.server        # http://127.0.0.1:3000
```

Mặc định `API_MODE=mock`, không cần key và không cần dữ liệu index. Mock nạp sẵn 3 PDF: `hci-reading-sample` (không có quiz), `hci-the-human` (8 câu) và `dsa-elementary-sorts` (4 câu). Chạy RAG thật: xem mục [RAG thật](#rag-thật).

1. **Chọn PDF** ở ô "Chọn tài liệu" (RAG có thêm form upload).
2. **Hỏi đáp M1**, bấm citation để mở và tô sáng đoạn nguồn.
3. **Làm quiz** ở khối "Tự kiểm tra theo tài liệu đang đọc" dưới trình đọc: chọn chủ đề và (không bắt buộc) đoạn nguồn → "Tải quiz" → "Nộp đáp án". Nút "Mở nguồn" / "Xem căn cứ" chuyển trình đọc tới đúng tài liệu, trang PDF và đoạn rồi tô sáng.
4. **Điểm** lưu trong bảng `quiz_attempts` của SQLite (`DATABASE_PATH`) và hiện lại ở "Kết quả đã lưu" sau khi khởi động lại server.

### Ca biên cần thử

| Ca | Cách thử | Kết quả đúng |
| --- | --- | --- |
| PDF chưa có quiz | Chọn `hci-reading-sample` (hoặc upload PDF khác) | Thông báo "PDF này chưa có quiz", không có form quiz; API `GET /quizzes` trả 404 `QUIZ_NOT_AVAILABLE`, catalog `has_quiz=false` |
| Chọn sai nguồn | `GET /api/v1/quizzes?document_id=hci-the-human&source_id=<source của DSA>` | 400 `SOURCE_NOT_FOUND`; nguồn thật nhưng không có câu hỏi hoặc khác chủ đề: 404 `QUIZ_NOT_FOUND`; chủ đề của tài liệu khác: 404 `QUIZ_TOPIC_NOT_FOUND`. `POST /quiz-attempts` trả cùng mã lỗi |
| Đáp án của tài liệu khác | Nộp câu trả lời của HCI cho DSA | 422 `ANSWERS_MISMATCH`, không lưu điểm |
| Đổi tài liệu khi đang làm quiz | Chọn tài liệu khác | Quiz, kết quả, lịch sử được làm mới theo tài liệu mới; phản hồi đến muộn bị bỏ |
| Khởi động lại | Nộp quiz, dừng server, chạy lại | Lịch sử điểm còn nguyên |

Kiểm chứng HTTP thật có khởi động lại (log mẫu ở `docs/t19-live-run.txt`):

```powershell
.venv\Scripts\python scripts/verify-t19-live.py
```

## Đối chiếu nguồn quiz với RAG/metadata

ID trong quiz bank cũ (`hci-p05-text`) không phải ID của T04/RAG (`src-<hash>-p0005-c0001-<hash>`), và một trang có thể có nhiều đoạn (DSA trang 3 có 8 đoạn). Vì vậy `data/quiz-bank.json` (schema `t19.quiz.v2`) mang thêm thông tin định danh, và `backend/quiz.py` ghép theo bằng chứng chứ không theo số trang:

- **Tài liệu**: theo `sha256` của PDF, không theo document ID. PDF nạp sẵn và bản upload cùng bytes dùng chung quiz; file khác bytes dù trùng ID hay số trang bị từ chối (`document_version_mismatch`).
- **Trang**: `page_number` là trang vật lý PDF (từ 1). `original_page_number` (trang slide/giáo trình, DSA = vật lý + 18) chỉ để hiển thị và kiểm tra nhất quán, không dùng để tìm nguồn.
- **Đoạn**: `evidence_quote` phải xuất hiện trong đúng một đoạn nguồn của trang đó (chuẩn hóa khoảng trắng, ký tự bullet). Không khớp hoặc khớp nhiều đoạn thì câu hỏi bị loại và tính vào `unresolved_count`; hệ thống không đoán.
- Kết quả là `source.source_id` thật của tài liệu đang mở, dùng được ngay với `/documents/{id}/sources` và trình đọc. Hai câu HCI trang 24 cùng nằm trong một đoạn nên trỏ cùng một đoạn.

Các lý do không có quiz (`reason`): `no_quiz_for_document`, `document_version_mismatch`, `sources_unavailable` (đúng file nhưng mock upload chưa có metadata đoạn), `evidence_unresolved`.

Bank vẫn ở trạng thái `draft_pending_bao_answer_key_review` (đáp án chờ rà soát), chỉ dùng luyện tập.

## API quiz

| API | Nội dung |
| --- | --- |
| `GET /api/v1/quizzes/catalog?document_id=` | Quiz của tài liệu đang mở: chủ đề, đoạn nguồn, `has_quiz`, `reason` |
| `GET /api/v1/quizzes?document_id=&topic_id=&source_id=` | Câu hỏi đã gắn nguồn thật; bỏ `topic_id` để lấy mọi chủ đề |
| `POST /api/v1/quiz-attempts` | Chấm và lưu; phải đủ đúng một đáp án cho mọi câu trong phạm vi chọn |
| `GET /api/v1/quiz-attempts?document_id=` | 50 lượt gần nhất của tài liệu |

## Xung đột đã xử lý khi ghép

- **Migration**: T11 dùng `002_quiz_attempts.sql` trùng số với `002_uploads.sql` của T16. Thứ tự hợp nhất là `001_initial`, `002_uploads`, `003_quiz_attempts` (`CREATE TABLE IF NOT EXISTS`, nên DB đã tạo từ nhánh T11 vẫn nâng cấp được và giữ điểm; lượt cũ thiếu nguồn thật không hiện trong lịch sử).
- **Contract**: thêm các schema `Quiz*` vào `contracts/schemas.json` và đường dẫn vào `scripts/generate-openapi.mjs`; `npm run contract:check` kiểm tra khớp và test đối chiếu mọi route với OpenAPI.
- **Route/app**: bỏ proxy Node, `run-app.mjs`, `quiz_api.py`; không còn `/files/documents/*.pdf` hay liên kết `#page=N`. PDF nạp sẵn phục vụ ở `/files/<id>.pdf` và `/documents/<id>/content`.
- **Frontend**: giữ trình đọc T16/T10 (đã gồm lớp chữ, bôi đen, tô nhiều dòng); quiz là `frontend/quiz.mjs` + `quiz-model.mjs` dùng lại `activateSource`. Mở nguồn chỉ thực hiện khi cùng tài liệu, ID đoạn và trang vật lý.
- **Thư viện mock**: `data/library/*.source-metadata.json` là metadata T04 của hai PDF trong `data/documents/` (tạo bằng `scripts/build-library-metadata.py`, `npm run verify:library` kiểm tra còn mới). RAG thật bỏ qua thư viện này và dùng metadata của index; khi đổi mode, nguồn cũ của cùng tài liệu bị thay thế để một đoạn không xuất hiện hai lần.

## RAG thật

Giữ nguyên hướng dẫn T16 dưới đây. Dữ liệu `retrieval/data`, `retrieval/index` không nằm trong git; chép từ ZIP T09.b/T16 và đặt `API_MODE=rag`, `GEMINI_API_KEY` trong `.env`. Quiz ghép được với tài liệu nạp sẵn vì SHA-256 của `the-human.pdf` và `dsa-elementary-sorts.pdf` trong repo khớp với index T09.b (`0fb7bbb6…`, `f96fe86e…`) và chunking T04 tái tạo đúng 71 và 77 đoạn.

**Giới hạn đã kiểm chứng**: máy phát triển không có runtime T09.b nên chưa chạy vòng M1 thật qua Gemini trong T19. Phần RAG được kiểm bằng pipeline giả dùng T04 thật (không embedding), gồm upload cùng bytes và ID đoạn khác nhau. 10 test adapter T16 cần runtime đó nên được `skip` có lý do khi thiếu.

## Kiểm thử T19

```powershell
.venv\Scripts\python -m unittest discover -s tests -p "test_*.py"   # npm run test:api
npm run test:frontend      # coordinates + quiz-model
npm run contract:check
npm run syntax:check
npm run verify:library
npm run test:e2e           # Edge/Chrome cài sẵn; có ca restart server thật
```

`tests/test_quiz.py`: bank, resolver (trang nhiều đoạn, trùng đoạn, trang gốc ≠ trang vật lý, sai SHA), API (sai nguồn, PDF chưa có quiz, đáp án sai), lưu điểm qua nhiều lần restart, nâng cấp DB T11, preloaded so với upload. `tests/e2e/quiz.spec.mjs`: mở nguồn tô sáng đúng đoạn, đổi tài liệu, chấm điểm, restart.

---

# Nền T16 — Pipeline tài liệu và API hỏi đáp

Nhánh này bàn giao FastAPI/SQLite, upload/storage, adapter nối T04 processing và T09 retrieval với module generation do T13 bàn giao, cùng UI dẫn nguồn T10.

T13 là dependency riêng. `requirements.txt` cài wheel tại `vendor/`; phiên bản, hash và commit nguồn được ghi trong `vendor/t13-dependency.json`. Source generation và báo cáo T13 thuộc nhánh `feat/t13-generation`.

## Chạy local

Cần Python 3.10+, Node.js 24.x và npm. Từ gốc repo:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
npm ci
Copy-Item .env.example .env
.venv\Scripts\python -m backend.server
```

Mở http://127.0.0.1:3000. Mặc định mock, không cần key. Muốn chạy thật:

1. Chép `runtime/retrieval/data/`, `index/` và `evaluation/` từ ZIP T16 vào `retrieval/` của checkout. Có thể dùng cùng dữ liệu trong ZIP T09.b.
2. Đặt `API_MODE=rag`, `GEMINI_API_KEY` và các đường dẫn `RAG_*` trong `.env`.
3. Khởi động lại server. Cấu hình deployment cho generation nằm ở `config/generation-m1.json`.

Không cần build lại embedding HCI/DSA. Câu hỏi/upload mới cần quota thật. Wheel T13 đã có prompt; T16 không cần chép thư mục source `generation/` để chạy. Key chỉ được đọc ở backend và không có trong gói bàn giao.

## API và giao diện

Chọn PDF, nhập câu hỏi rồi bấm citation để về đúng file/trang. Phạm vi collection tìm trên mọi index sẵn sàng hoặc danh sách document IDs. Text bôi đen phải nằm trong một source; đoạn đi qua nhiều source cần chọn lại hoặc bỏ chọn.

| API | Nội dung |
| --- | --- |
| `GET /api/v1/health` | Mode mock/rag và DB |
| `GET /api/v1/documents` | Tài liệu sẵn sàng |
| `POST /api/v1/documents/upload` | Multipart: file, subject |
| `GET /api/v1/documents/{id}/status` | Processing/ready/failed |
| `GET /api/v1/documents/{id}/sources` | Tài liệu/trang/source metadata |
| `GET /api/v1/documents/{id}/content` | Bytes PDF cho viewer |
| `POST /api/v1/questions` | Q&A, 201 khi có output hợp lệ |
| `GET /api/v1/questions?document_id=...` | Lịch sử theo tài liệu |
| `GET /api/v1/questions?scope=collection` | Lịch sử collection |

Contract: `contracts/schemas.json`; Swagger: `/docs`.

```json
{"document_id":"hci-the-human","question":"Theo slide, tri giác thị giác gồm hai giai đoạn nào?","level":"M1"}
```

Thêm `source_id`, `selected_text` để hỏi đoạn đã chọn. Quote trả về giữ nguyên văn từ T13. T16 ánh xạ `source_id` của module thành `id` trong public citation.

```json
{"scope":"collection","document_ids":["hci-the-human","dsa-elementary-sorts"],"question":"Theo The Human, tri giác thị giác gồm những giai đoạn nào?","level":"M1"}
```

`document_id` của collection là tùy chọn để giữ file đang đọc; từng citation có document ID riêng. Response không có file neo trả null. Phạm vi truy xuất không phụ thuộc ID được dùng để lưu quan hệ DB.

JSON tối đa 16 KiB; PDF tối đa 20 MiB/100 trang. RAG chỉ báo upload ready sau khi xử lý/index xong. PDF scan/trắng/không có đoạn truy xuất được báo lỗi. Upload cùng bytes giữ ID; cùng tên nhưng khác bytes tạo ID khác. Upload hiện chờ xử lý trong request.

## Lỗi và logs

T16 giữ hai mode rõ ràng. RAG hiện dùng M1 từ T13; M2/M3 trả LEVEL_NOT_SUPPORTED, thuộc T17. Output lỗi sau giới hạn repair của T13 được trả lỗi HTTP và không lưu như câu trả lời hợp lệ. Lỗi quota/timeout/API tách khỏi thiếu căn cứ; không tự retry HTTP hoặc tự đổi model.

Logs ở `data/rag-runtime/queries/{query_id}/`: request, retrieval/context, generation attempts và result/error. Index upload/cache được giữ trong runtime và tải lại khi restart. Error có query ID để tra logs.

Trang vật lý bắt đầu từ 1; DSA 1–16 tương ứng trang gốc 19–34. Bbox là vùng source, chưa phải vùng quote riêng. Viewer tải PDF qua endpoint content trong một request để tránh phần mềm tải file can thiệp URL/range.

## Kiểm chứng T16

```powershell
.venv\Scripts\python -m pip install -r requirements-dev.txt reportlab==4.4.9
.venv\Scripts\python -m unittest discover -s tests -p "test_*.py"
npm run contract:check
npm run test:frontend
npm run test:e2e
```

29 test backend/upload/adapter, 2 test tọa độ và 3 E2E mock. Test của module generation được bàn giao riêng trong T13.

HTTP live cần server RAG đang chạy và có gọi API thật:

```powershell
.venv\Scripts\python scripts/verify-pipeline-live.py --base-url http://127.0.0.1:3000 --out output/live-new
```

Script `verify-reader-live.mjs` dùng cổng 3016 của môi trường kiểm chứng. `--replay` dùng các response thật đã lưu ở `output/verification/t16-live-v1/`; không tính là model vừa sinh lại. Kết quả và giới hạn: [báo cáo T16](docs/T16.md).

## T18: Lưu và khôi phục phiên đọc

Module độc lập `reading_sessions` dùng FastAPI + SQLite, lưu tiến độ, hỏi đáp, feedback, quiz, mức hỗ trợ và chế độ thử nghiệm; hỗ trợ ghi sự kiện có nhận diện gửi lại, khôi phục phiên và xuất CSV/JSONL.

Chạy `.venv\Scripts\python -m reading_sessions --port 3018`, sau đó mở `http://127.0.0.1:3018/docs`. Mặc định dùng `data/t18.sqlite`; truyền `--database` để dùng cùng DB với T06/T16. Chạy `.venv\Scripts\python scripts/verify-t18.py` để kiểm thử và xuất kết quả. Phần nối giao diện app chung thực hiện ở T25.

Xem [báo cáo T18](docs/T18-BAO-CAO.md), [contract và hướng dẫn tích hợp](docs/t18/CONTRACT.md), [mẫu sự kiện](contracts/t18/examples/session-flow.json).

Kịch bản trình bày kết quả và trao đổi với T08/T16/T25 nằm trong [tài liệu thảo luận T18](docs/t18/KICH-BAN-THAO-LUAN.md).

## T22 — Đề nghị đổi mức và baseline M1

Module phiên đọc cung cấp API đề nghị, xác nhận/từ chối, giữ mức và chế độ `baseline_m1`. Chạy `.venv\Scripts\python -m reading_sessions --database data/t22.sqlite --port 3022`, mở Swagger ở `http://127.0.0.1:3022/docs`. Chạy `.venv\Scripts\python scripts/verify-t22.py` để kiểm thử và tạo ví dụ API.

Ngưỡng quiz 60%/80% là cấu hình mẫu chờ nhóm xác nhận. Xem [báo cáo T22](docs/T22-BAO-CAO.md), [contract cho T25](docs/t22/CONTRACT.md) và [luồng request/response](contracts/t22/examples/session-flow.json).
