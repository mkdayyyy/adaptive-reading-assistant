# T17 — Pipeline tài liệu và ba mức giải thích

Ứng dụng dùng FastAPI/SQLite của T16, PDF processing T04, retrieval T09 và UI dẫn nguồn T10. T17 mở rộng RAG thật cho M1, M2 và M3 trên endpoint hỏi đáp hiện có.

`requirements.txt` cài module generation 0.2.0 từ `generation/`. Wheel tại `vendor/` lưu bản T13 mà T16 đã dùng trước khi nâng cấp. Xem [hướng dẫn và kiểm chứng T17](docs/T17.md).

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

Index HCI/DSA dùng lại từ T09. Câu hỏi và upload mới cần quota Gemini. Key chỉ được đọc ở backend.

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

Chọn `level` là `M1`, `M2` hoặc `M3`. Thêm `source_id`, `selected_text` để hỏi đoạn đã chọn. Quote giữ nguyên văn từ nguồn. API ánh xạ `source_id` của module thành `id` trong citation.

```json
{"scope":"collection","document_ids":["hci-the-human","dsa-elementary-sorts"],"question":"Theo The Human, tri giác thị giác gồm những giai đoạn nào?","level":"M1"}
```

`document_id` của collection là tùy chọn để giữ file đang đọc; từng citation có document ID riêng. Response không có file neo trả null. Phạm vi truy xuất không phụ thuộc ID được dùng để lưu quan hệ DB.

JSON tối đa 16 KiB; PDF tối đa 20 MiB/100 trang. RAG chỉ báo upload ready sau khi xử lý/index xong. PDF scan/trắng/không có đoạn truy xuất được báo lỗi. Upload cùng bytes giữ ID; cùng tên nhưng khác bytes tạo ID khác. Upload hiện chờ xử lý trong request.

## Lỗi và logs

RAG trả HTTP 201 với `answered` hoặc `insufficient_evidence`. Output sai định dạng hoặc sai citation được gửi sửa tối đa một lần với cùng tập nguồn. Lỗi quota, timeout và output vẫn sai sau lượt sửa được trả thành lỗi HTTP. Model được đặt trong config.

Logs ở `data/rag-runtime/queries/{query_id}/`: request, retrieval/context, generation attempts và result/error. Index upload/cache được giữ trong runtime và tải lại khi restart. Error có query ID để tra logs.

Trang vật lý bắt đầu từ 1; DSA 1–16 tương ứng trang gốc 19–34. Bbox là vùng source, chưa phải vùng quote riêng. Viewer tải PDF qua endpoint content trong một request để tránh phần mềm tải file can thiệp URL/range.

## Kiểm chứng

```powershell
.venv\Scripts\python -m pip install -r requirements-dev.txt reportlab==4.4.9
.venv\Scripts\python -m unittest discover -s tests -p "test_*.py"
npm run contract:check
npm run test:frontend
npm run test:e2e
```

Suite Python có kiểm tra ba mức RAG, từ chối, citation và lượt sửa JSON.

HTTP live cần server RAG đang chạy và có gọi API thật:

```powershell
.venv\Scripts\python scripts/verify-pipeline-live.py --base-url http://127.0.0.1:3000 --out output/live-new
```

Script `verify-reader-live.mjs` dùng cổng 3016. `--replay` phát lại response của đợt T16. Xem [báo cáo T16](docs/T16.md) và [đợt kiểm thử dev T17](docs/T17.md).
