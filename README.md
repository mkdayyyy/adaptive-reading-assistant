# Trạm đọc — skeleton ứng dụng đọc hiểu có dẫn nguồn

Ứng dụng mẫu của Nhóm 4 gồm giao diện đọc PDF, HTTP API, SQLite và hợp đồng dữ liệu dùng chung. Mở PDF hai trang, chọn một đoạn nguồn, gửi câu hỏi, nhận giải thích ở mức M1/M2/M3 rồi bấm dẫn nguồn để quay về đúng trang và vùng văn bản. Câu hỏi và phản hồi được lưu vào DB.

Backend chạy bằng **Python + FastAPI**, dùng SQLite tích hợp của Python để lưu dữ liệu. Frontend giữ nguyên giao diện và API contract; Node.js/npm phục vụ dependency PDF.js cùng các công cụ kiểm tra frontend, PDF và trình duyệt.

## Chạy trên máy thành viên

Cần **Python 3.10 trở lên**, **Node.js 24.x**, npm đi kèm và trình duyệt hiện đại. Chạy các lệnh từ thư mục gốc repo. Không cần Docker, cài SQLite riêng hay API key.

```powershell
python --version
node --version
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
npm ci
.venv\Scripts\python -m backend.server --reload
```

Nếu Windows nhận lệnh `py` thay vì `python`, dùng `py -3 -m venv .venv` để tạo môi trường. Không cần kích hoạt venv khi gọi trực tiếp `.venv\Scripts\python`. Trên macOS/Linux, tạo venv bằng `python3 -m venv .venv` và thay `.venv\Scripts\python` bằng `.venv/bin/python` trong các lệnh.

Mở **http://localhost:3000**. Máy chủ FastAPI mặc định lắng nghe ở `127.0.0.1:3000`, phục vụ cả frontend và API nên không cần chạy thêm một terminal frontend. `--reload` theo dõi thay đổi backend Python; sau khi sửa HTML/CSS/JS frontend, tải lại trang trình duyệt. Kiểm tra máy chủ tại **http://localhost:3000/api/v1/health**; tài liệu API tương tác có tại **http://localhost:3000/docs** và **http://localhost:3000/redoc**.

Nếu muốn cấu hình riêng, sao chép file mẫu **trước khi chạy**:

```powershell
Copy-Item .env.example .env
```

Trên Bash dùng `cp .env.example .env`. Bỏ qua bước này vẫn chạy được với giá trị mặc định. Khi chạy không cần chế độ theo dõi file:

```powershell
.venv\Scripts\python -m backend.server
```

Có thể dùng `npm run dev` (có reload) hoặc `npm start` (không reload) làm lệnh tắt để khởi động cùng backend Python. Script tìm Python theo biến `PYTHON_EXECUTABLE`, môi trường `.venv` của repo rồi đến `python`/`py` trên máy. Cài dependency Python vào đúng môi trường trước khi chạy.

Lần đầu khởi động, backend tự tạo `data/app.sqlite`, áp dụng migration trong `backend/migrations/` rồi seed tài liệu, hai trang và bốn đoạn nguồn từ `data/source-metadata.json`. Khởi động lại vẫn giữ câu hỏi và phản hồi đã lưu; migration có bảng ghi phiên bản để không chạy lặp. Cấu trúc DB và API được giữ nguyên khi chuyển từ backend Node.js sang FastAPI nên có thể tiếp tục dùng dữ liệu đã lưu.

| Biến môi trường | Mặc định | Ý nghĩa |
| --- | --- | --- |
| `HOST` | `127.0.0.1` | Địa chỉ máy chủ local |
| `PORT` | `3000` | Cổng HTTP; đổi khi máy đang có tiến trình dùng cổng này |
| `DATABASE_PATH` | `./data/app.sqlite` | Đường dẫn SQLite, tương đối với thư mục đang chạy lệnh |
| `API_MODE` | `mock` | Phiên bản này chỉ chấp nhận `mock` |
| `PYTHON_EXECUTABLE` | Không đặt | Đặt trong terminal cho lệnh npm: đường dẫn tới Python đã cài dependency, ví dụ `$env:PYTHON_EXECUTABLE = 'C:\Python312\python.exe'` |
| `PLAYWRIGHT_EXECUTABLE_PATH` | Không đặt | Tùy chọn khi chạy E2E: đường dẫn đầy đủ đến Chrome/Edge/Chromium |

`.env.example` chỉ chứa cấu hình local, không chứa API key thật. `.env`, file SQLite và file phụ WAL/SHM được Git bỏ qua. Không thêm khóa dịch vụ vào frontend hoặc file mẫu khi tích hợp AI sau này.

## Cấu trúc repo

```text
backend/
  server.py                  Điểm khởi động FastAPI/Uvicorn, đọc cấu hình .env
  app.py                     Route, kiểm tra payload, phục vụ frontend/PDF
  database.py                SQLite, migration và seed
  mock.py                    Chọn nguồn và trả lời mẫu theo M1/M2/M3
  contracts.py               Kiểm tra request/response theo JSON Schema chung
  migrations/001_initial.sql Bảng tài liệu, trang, nguồn, câu hỏi, phản hồi
frontend/
  index.html                 Giao diện đọc và hỏi
  app.mjs                    Gọi API, render PDF.js, tô nguồn và lịch sử
  styles.css                 Giao diện responsive
contracts/
  schemas.json               JSON Schema chính thức cho request/response
  openapi.json               OpenAPI 3.1 được sinh từ schemas.json
shared/
  contracts.mjs              Kiểm tra contract bằng Ajv cho công cụ JavaScript
  coordinates.mjs            Chuyển bbox PDF sang vùng hiển thị
data/
  hci-reading-sample.pdf      PDF nguồn thật, 2 trang
  source-metadata.json       Xuất xứ, SHA-256, page và bbox trích từ PDF
  app.sqlite                 DB runtime tự tạo, không commit
scripts/
  python.mjs                 Chọn Python để chạy server và test từ lệnh npm
  build-fixture.mjs           Tái tạo PDF và metadata
  verify-fixture.mjs          Đối chiếu metadata với PDF thực tế
  generate-openapi.mjs        Sinh/kiểm tra OpenAPI
tests/                       Kiểm tra API, DB và chuyển đổi tọa độ
requirements.txt             Dependency backend Python
requirements-dev.txt         Dependency backend và HTTP client cho test
```

## API contract chung

Base URL: `http://localhost:3000/api/v1`. Tất cả request POST dùng `Content-Type: application/json`, body tối đa **16 KiB**. `contracts/schemas.json` là nguồn định nghĩa chính thức; backend Python kiểm tra cả request và response theo schema này, không tự ép kiểu hoặc bỏ trường dư. FastAPI phục vụ cùng contract OpenAPI tại `/api/v1/openapi.json`; `/docs` và `/redoc` sử dụng contract này.

| Phương thức | Đường dẫn sau `/api/v1` | Kết quả |
| --- | --- | --- |
| `GET` | `/health` | Trạng thái, chế độ mock, loại DB và phiên bản schema |
| `GET` | `/documents` | `{ "documents": [...] }` |
| `GET` | `/documents/:documentId/sources` | Toàn bộ metadata tài liệu, trang và đoạn nguồn |
| `POST` | `/questions` | `201`, câu trả lời và `citations` chứa đầy đủ page/bbox |
| `GET` | `/questions?document_id=hci-reading-sample` | `{ "questions": [...] }`, tối đa 50 câu gần nhất, mới nhất trước; `document_id` bắt buộc |
| `POST` | `/questions/:questionId/feedback` | Ghi nhận đã hiểu/chưa hiểu, đề xuất mức cần xác nhận |
| `GET` | `/openapi.json` | File contract tại `/api/v1/openapi.json` |

PDF được phục vụ riêng tại `/files/hci-reading-sample.pdf`. Các ID đoạn nguồn mẫu là `s1-visibility`, `s2-control` ở trang 1 và `s3-feedback`, `s4-adaptation` ở trang 2.

Ví dụ POST `/api/v1/questions`:

```json
{
  "document_id": "hci-reading-sample",
  "question": "Hiển thị trạng thái hệ thống là gì?",
  "level": "M1",
  "source_id": "s1-visibility"
}
```

`document_id`, `question`, `level` bắt buộc. `question` dài 3–1000 ký tự và phải có nội dung; `level` là `M1`, `M2` hoặc `M3`. `source_id` tùy chọn: truyền khi người dùng đã chọn đoạn; bỏ đi để mock tìm nguồn theo từ khóa trong câu hỏi. Truyền ID nguồn không thuộc tài liệu trả lỗi `400`.

Response minh họa đúng cấu trúc và đoạn nguồn mẫu; `id` cùng `created_at` được sinh mới mỗi lần gọi:

```json
{
  "id": "b8e59548-7ced-40f7-9d3d-03e9fe12a137",
  "document_id": "hci-reading-sample",
  "question": "Hiển thị trạng thái hệ thống là gì?",
  "level": "M1",
  "mode": "mock",
  "status": "answered",
  "answer": "Hệ thống cần cho người học biết điều gì đang diễn ra. Khi tải tài liệu, hãy hiển thị tiến độ; khi hoàn tất, hãy báo kết quả hoặc bước tiếp theo.",
  "citations": [
    {
      "id": "s1-visibility",
      "document_id": "hci-reading-sample",
      "page_number": 1,
      "bbox": { "x": 48, "y": 244.589, "width": 389.252, "height": 72.848 },
      "coordinate_system": "pdf_points_top_left",
      "text": "A system should keep learners informed about what is happening. When a document loads, show a visible progress indicator and current state. After the operation finishes, confirm success or explain the next action. Visible status reduces uncertainty while students wait for a response.",
      "section": "Visibility of system status"
    }
  ],
  "created_at": "2026-10-21T10:00:00.000Z"
}
```

Gọi thử bằng PowerShell trong terminal khác khi ứng dụng đang chạy:

```powershell
Invoke-RestMethod http://localhost:3000/api/v1/health

$questionBody = @{
  document_id = 'hci-reading-sample'
  question = 'Hiển thị trạng thái hệ thống là gì?'
  level = 'M1'
  source_id = 's1-visibility'
} | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri http://localhost:3000/api/v1/questions -ContentType 'application/json; charset=utf-8' -Body ([System.Text.Encoding]::UTF8.GetBytes($questionBody))
```

Feedback gửi `{ "understood": false }` tới `/api/v1/questions/<id-vừa-nhận>/feedback`. Với câu trả lời M1, response là `{ "question_id": "<id-vừa-nhận>", "understood": false, "current_level": "M1", "suggested_level": "M2", "requires_confirmation": true }`. Backend lưu phản hồi và đề xuất; giao diện chỉ đổi mức cho câu hỏi tiếp theo sau khi người học xác nhận. Câu trả lời đã lưu vẫn giữ mức ban đầu.

Nếu không chọn nguồn và câu hỏi không khớp chủ đề mẫu, API trả `status: "insufficient_evidence"` và `citations: []`. Các lỗi API dùng cùng envelope:

```json
{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "Dữ liệu yêu cầu không đúng schema.",
    "details": []
  }
}
```

`details` là trường tùy chọn. HTTP `400`: JSON, đường dẫn hoặc ID nguồn không hợp lệ; `404`: không tìm thấy tài liệu/câu hỏi/tài nguyên; `413`: quá 16 KiB; `415`: sai Content-Type; `422`: sai schema, trường dư, mức không hợp lệ hoặc thiếu query `document_id`. Lỗi nội bộ trả `500` theo cùng envelope.

Khi sửa contract, sửa `contracts/schemas.json`, cập nhật route/frontend liên quan rồi chạy:

```powershell
npm run contract:build
npm run contract:check
```

Commit cả schema và OpenAPI đã sinh. `contract:check` báo lỗi khi OpenAPI lệch schema; frontend và backend khác ngôn ngữ có thể dùng OpenAPI này để triển khai cùng API.

## PDF mẫu và quy ước bounding box

`data/hci-reading-sample.pdf` là PDF thật với văn bản có thể chọn, gồm **2 trang 612 × 792 points**, mỗi trang có hai đoạn HCI. Đây là ghi chú tiếng Anh tự soạn cho dữ liệu thử của project, ghi tác giả Nhóm 4, giấy phép `CC0-1.0`; xuất xứ nằm ở `document.provenance`. Tài liệu này không phải bản trích giáo trình hay file đề xuất đề tài một trang của nhóm.

Trang 1: khả năng quan sát trạng thái hệ thống; quyền kiểm soát của người dùng. Trang 2: phản hồi có ý nghĩa; hỗ trợ thích ứng. `document.sha256` ràng buộc metadata với đúng bytes của PDF. Đoạn trích và tọa độ được lấy từ PDF.js `getTextContent()` khi tạo fixture; bbox là hình chữ nhật bao các dòng, tính cả vùng ascent/descent của font.

| Trường | Quy ước |
| --- | --- |
| `page_number` | Bắt đầu từ **1**, cùng số trang người đọc thấy |
| `coordinate_system` | Luôn là `pdf_points_top_left` |
| `bbox.x`, `bbox.y` | Góc trên trái, trên trang PDF chưa xoay; x tăng sang phải, y tăng xuống dưới |
| `bbox.width`, `bbox.height` | Chiều rộng/cao theo PDF points; **1 point = 1/72 inch** |
| `pages[].width`, `height`, `rotation` | Kích thước và góc xoay trang nguồn; fixture có rotation 0 |

Ví dụ đoạn `s1-visibility` ở trang 1 có bbox `{ "x": 48, "y": 244.589, "width": 389.252, "height": 72.848 }`. Đây là tọa độ tài liệu, không phải pixel màn hình hay giá trị chuẩn hóa 0–1.

Frontend dùng `shared/coordinates.mjs` với **viewport PDF.js thực tế đang render** để đổi bbox sang CSS pixels, bao gồm zoom và phép đổi trục y của PDF. Canvas có kích thước CSS bằng viewport; `devicePixelRatio` chỉ tăng độ phân giải bitmap canvas. Không nhân bbox với `devicePixelRatio`, vì thao tác đó sẽ làm vùng tô lệch trên màn hình mật độ cao.

Kiểm tra PDF và toàn bộ metadata:

```powershell
npm run verify:sources
```

Lệnh mở lại PDF để kiểm tra SHA-256, số trang/kích thước, từng câu trích và bbox; metadata sai sẽ làm lệnh thất bại. Để tái tạo có tính xác định từ nội dung gốc trong script:

```powershell
npm run fixture:build
npm run verify:sources
```

Với cùng script và dependency trong lockfile, PDF và metadata được tạo lại giữ nguyên nội dung/bytes. Sau khi sửa fixture, commit cả PDF lẫn JSON và khởi động lại backend để seed dữ liệu mới.

## Kiểm tra trước khi bàn giao

```powershell
.venv\Scripts\python -m pip install -r requirements-dev.txt
npm run check
npm run test:e2e
```

`check` kiểm tra OpenAPI, đối chiếu PDF/metadata, chạy test API/DB bằng Python và test tọa độ bằng Node.js. Chỉ chạy test Python bằng:

```powershell
.venv\Scripts\python -m unittest discover -s tests -p 'test_*.py'
```

Test API dùng DB riêng; E2E khởi động máy chủ FastAPI với **DB tạm độc lập**, không dùng dữ liệu học trong `data/app.sqlite`.

E2E dùng Playwright. Cấu hình tự tìm Chrome/Edge được hỗ trợ trên máy; nếu không tìm thấy trình duyệt, cài Chromium của Playwright rồi chạy lại:

```powershell
npx playwright install chromium
npm run test:e2e
```

Hoặc đặt `PLAYWRIGHT_EXECUTABLE_PATH` trong terminal tới file thực thi trình duyệt. Ví dụ PowerShell: `$env:PLAYWRIGHT_EXECUTABLE_PATH = 'C:\Program Files\Google\Chrome\Application\chrome.exe'`. Chỉ đặt khi đường dẫn đó tồn tại rồi chạy `npm run test:e2e` trong cùng terminal.

Kiểm tra thủ công trên giao diện sau khi chạy `npm run dev`:

1. Chờ trạng thái kết nối và PDF trang 1 xuất hiện; bấm một đoạn tô màu để xem đúng câu trích.
2. Chọn `Visibility of system status`, hỏi về trạng thái hệ thống ở M1 rồi bấm dẫn nguồn trong câu trả lời: phải về trang 1 và tô đúng đoạn.
3. Chọn `Adaptive help`, hỏi về thích ứng rồi bấm dẫn nguồn: phải về trang 2, tương ứng đoạn `s4-adaptation`. Dùng cả nút trang trước/sau.
4. Thử phóng to, thu nhỏ và “Vừa trang”; khung nguồn phải bám đúng văn bản, kể cả sau khi đổi kích thước cửa sổ.
5. Với câu trả lời M1, bấm “Chưa hiểu”: mức vẫn M1 khi mới nhận đề xuất. Bấm “Giữ mức hiện tại” để bỏ qua; gửi phản hồi lại rồi xác nhận chuyển M2 để áp dụng cho câu hỏi tiếp theo.
6. Tải lại trang, mở câu hỏi gần đây; dừng máy chủ bằng Ctrl+C rồi chạy lại và kiểm tra lịch sử còn tồn tại. Có thể đối chiếu bằng GET `/api/v1/questions?document_id=hci-reading-sample`.
7. Bỏ chọn nguồn, hỏi một chủ đề ngoài tài liệu: hiển thị thiếu bằng chứng và không tạo dẫn nguồn giả.

## Phạm vi hiện tại

Đây là skeleton có frontend gọi API FastAPI và DB thật. Câu trả lời là nội dung mẫu viết sẵn, được chọn theo đoạn nguồn hoặc từ khóa, có ba mức chi tiết; chế độ `mock` không gọi mô hình AI và chưa thực hiện truy xuất RAG. Các bước tiếp theo của nhóm có thể thay phần mock bằng dịch vụ RAG trong backend Python theo contract, bổ sung quiz và đánh giá người dùng. Phiên bản hiện tại chưa có đăng nhập/phân quyền production hay luồng quiz.

## T06: Upload và trạng thái PDF

`POST /api/v1/documents/upload` nhận `multipart/form-data` với đúng hai trường: `file` (PDF) và `subject` (tên môn học tự do, 1–200 ký tự). Giới hạn mặc định là **20 MiB và 100 trang**. Backend kiểm tra đuôi `.pdf`, chữ ký PDF, kích thước, khả năng đọc PDF và các trang bằng `pdfplumber`. Lỗi trả JSON `{ "error": { "code": "...", "message": "..." } }` với HTTP 413, 415 hoặc 422. Các POST JSON cũ vẫn giới hạn 16 KiB; upload dùng giới hạn PDF riêng.

```powershell
$response = curl.exe -s -X POST -F "file=@data/hci-reading-sample.pdf;type=application/pdf" -F "subject=Tương tác người máy" http://localhost:3000/api/v1/documents/upload | ConvertFrom-Json
$response
curl.exe "http://localhost:3000/api/v1/documents/$($response.document_id)/status"
```

Upload mới trả HTTP 201 với `document_id`, `status: ready`, `duplicate: false`; upload lại cùng nội dung trả HTTP 200, cùng ID và `duplicate: true`. ID là SHA-256 của **nội dung**, không dựa vào tên tệp. PDF được lưu ở `data/uploads/<sha256>.pdf` và phục vụ tại `/files/<sha256>.pdf`; metadata trang, tên môn và trạng thái được lưu trong SQLite. Tên môn không bị giới hạn theo danh sách cố định. `GET /api/v1/documents/{document_id}/status` trả `processing` trong khi đang kiểm tra, `ready` sau khi kiểm tra và lưu xong, hoặc `failed` cùng `error` khi xử lý lỗi hay bị gián đoạn. Upload lỗi trước khi có hash hợp lệ trả lỗi ngay; PDF hỏng sau bước lưu tạm có status `failed` và trả lỗi ngay cho request upload. Tài liệu tải lên chưa có đoạn nguồn trích dẫn, nên `/sources` trả mảng `sources` rỗng; phần trả lời mock chưa thể dẫn nguồn cho chúng.

Chạy test upload và API bằng `.venv\Scripts\python -m unittest discover -s tests -p test_*.py`. Thư mục `data/uploads/` được Git bỏ qua.
