# T16 — Pipeline tài liệu và API hỏi đáp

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
