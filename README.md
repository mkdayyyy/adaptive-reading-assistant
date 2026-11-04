# Trạm đọc — skeleton ứng dụng đọc hiểu có dẫn nguồn

Ứng dụng mẫu của Nhóm 4 gồm giao diện đọc PDF, HTTP API, SQLite và hợp đồng dữ liệu dùng chung. Mở PDF hai trang, chọn một đoạn nguồn, gửi câu hỏi, nhận giải thích ở mức M1/M2/M3 rồi bấm dẫn nguồn để quay về đúng trang và vùng văn bản. Câu hỏi và phản hồi được lưu vào DB.

Node.js phục vụ trình đọc, hỏi đáp và proxy API; Python/FastAPI phụ trách lọc, chấm quiz và lưu kết quả vào cùng SQLite. Hai dịch vụ được khởi động cùng nhau, frontend chỉ gọi một origin và API contract dùng chung được định nghĩa trong repo.

## Chạy trên máy thành viên

Cần **Node.js 24.x**, **Python 3.10+**, npm/pip và trình duyệt hiện đại. SQLite dùng thư viện có sẵn của Node/Python; không cần cài SQLite riêng hay API key.

```powershell
node --version
python --version
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
npm ci
npm run dev
```

Mở **http://localhost:3000**. `npm run dev` khởi động FastAPI cho quiz ở cổng 8000 và Node.js cho giao diện/API hiện có ở cổng 3000; cả hai dùng chung SQLite. Một lệnh Ctrl+C dừng cả hai. Node theo dõi thay đổi backend; sau khi sửa HTML/CSS/JS frontend, tải lại trang.

Trên Bash/macOS/Linux, tạo môi trường và cài gói bằng `python3 -m venv .venv` và `./.venv/bin/python -m pip install -r requirements.txt`. Sau đó vẫn chạy `npm run dev`.

Nếu muốn cấu hình riêng, sao chép file mẫu **trước khi chạy**:

```powershell
Copy-Item .env.example .env
```

Trên Bash dùng `cp .env.example .env`. Bỏ qua bước này vẫn chạy được với giá trị mặc định. Khi chạy không cần chế độ theo dõi file:

```powershell
npm start
```

Lần đầu khởi động, FastAPI tạo bảng lưu kết quả quiz; Node tạo `data/app.sqlite`, áp dụng migration trong `backend/migrations/` rồi seed tài liệu, hai trang và bốn đoạn nguồn từ `data/source-metadata.json`. Cả hai dùng chung đường dẫn DB. Khởi động lại vẫn giữ câu hỏi, phản hồi và kết quả quiz; migration có bảng ghi phiên bản để không chạy lặp. Nếu Node in `ExperimentalWarning` cho `node:sqlite`, đó là cảnh báo API SQLite tích hợp của Node 24, không phải thông báo khởi động thất bại.

| Biến môi trường | Mặc định | Ý nghĩa |
| --- | --- | --- |
| `HOST` | `127.0.0.1` | Địa chỉ máy chủ local |
| `PORT` | `3000` | Cổng HTTP; đổi khi máy đang có tiến trình dùng cổng này |
| `DATABASE_PATH` | `./data/app.sqlite` | Đường dẫn SQLite, tương đối với thư mục đang chạy lệnh |
| `API_MODE` | `mock` | Phiên bản này chỉ chấp nhận `mock` |
| `QUIZ_API_URL` | `http://127.0.0.1:8000` | URL nội bộ của dịch vụ FastAPI chấm quiz |
| `PLAYWRIGHT_EXECUTABLE_PATH` | Không đặt | Tùy chọn khi chạy E2E: đường dẫn đầy đủ đến Chrome/Edge/Chromium |

`.env.example` chỉ chứa cấu hình local, không chứa API key thật. `.env`, file SQLite và file phụ WAL/SHM được Git bỏ qua. Không thêm khóa dịch vụ vào frontend hoặc file mẫu khi tích hợp AI sau này.

## Cấu trúc repo

```text
backend/
  server.mjs                 Điểm khởi động HTTP
  app.mjs                    Route, kiểm tra payload, phục vụ frontend/PDF
  database.mjs               SQLite, migration và seed
  quiz_api.py                FastAPI lọc quiz, chấm answer key và lưu kết quả
  mock.mjs                   Chọn nguồn và trả lời mẫu theo M1/M2/M3
  migrations/001_initial.sql Bảng tài liệu, trang, nguồn, câu hỏi, phản hồi
  migrations/002_quiz_attempts.sql Bảng lịch sử nộp quiz
frontend/
  index.html                 Giao diện thư viện, đọc và hỏi
  app.mjs                    Gọi API, render PDF.js, tô nguồn và lịch sử
  styles.css                 Giao diện responsive
  library.css                Danh sách ba PDF trong thư viện tài liệu
  quiz.css                   Giao diện lọc, nộp và xem kết quả quiz
contracts/
  schemas.json               JSON Schema chính thức cho request/response
  openapi.json               OpenAPI 3.1 được sinh từ schemas.json
shared/
  contracts.mjs              Hàm validate contract bằng Ajv
  coordinates.mjs            Chuyển bbox PDF sang vùng hiển thị
data/
  hci-reading-sample.pdf      PDF nguồn thật, 2 trang
  documents/                  PDF T06: The Human và Elementary Sorts
  quiz-bank.json              Câu hỏi, answer key, giải thích, nguồn tham chiếu
  source-metadata.json       Xuất xứ, SHA-256, page và bbox trích từ PDF
  app.sqlite                 DB runtime tự tạo, không commit
scripts/
  run-app.mjs                 Khởi chạy/dừng Node và FastAPI cùng nhau
  build-fixture.mjs           Tái tạo PDF và metadata
  verify-fixture.mjs          Đối chiếu metadata với PDF thực tế
  generate-openapi.mjs        Sinh/kiểm tra OpenAPI
tests/                       Kiểm tra API, DB và chuyển đổi tọa độ
```

## API contract chung

Base URL: `http://localhost:3000/api/v1`. Tất cả request POST dùng `Content-Type: application/json`, body tối đa **16 KiB**. `contracts/schemas.json` là nguồn định nghĩa chính thức; `shared/contracts.mjs` kiểm tra cả request và response tại backend, không tự ép kiểu hoặc bỏ trường dư.

| Phương thức | Đường dẫn sau `/api/v1` | Kết quả |
| --- | --- | --- |
| `GET` | `/health` | Trạng thái, chế độ mock, loại DB và phiên bản schema |
| `GET` | `/documents` | `{ "documents": [...] }` |
| `GET` | `/documents/:documentId/sources` | Toàn bộ metadata tài liệu, trang và đoạn nguồn |
| `POST` | `/questions` | `201`, câu trả lời và `citations` chứa đầy đủ page/bbox |
| `GET` | `/questions?document_id=hci-reading-sample` | `{ "questions": [...] }`, tối đa 50 câu gần nhất, mới nhất trước; `document_id` bắt buộc |
| `POST` | `/questions/:questionId/feedback` | Ghi nhận đã hiểu/chưa hiểu, đề xuất mức cần xác nhận |
| `GET` | `/quizzes/catalog` | Tài liệu, topic và source ID có trong ngân hàng quiz |
| `GET` | `/quizzes?document_id=...&topic_id=...&source_id=...` | Quiz đúng tài liệu/topic; `source_id` tùy chọn. Response không gửi answer key |
| `POST` | `/quiz-attempts` | Chấm đáp án bằng answer key trong JSON và lưu answers/score vào SQLite |
| `GET` | `/quiz-attempts?document_id=...` | Tối đa 50 kết quả quiz đã lưu gần nhất |
| `GET` | `/openapi.json` | File contract tại `/api/v1/openapi.json` |

PDF được phục vụ riêng tại `/files/hci-reading-sample.pdf`. Các ID đoạn nguồn mẫu là `s1-visibility`, `s2-control` ở trang 1 và `s3-feedback`, `s4-adaptation` ở trang 2.
Quiz source mở PDF tương ứng tại `/files/documents/hci-the-human.pdf` hoặc `/files/documents/dsa-elementary-sorts.pdf`, đúng trang theo metadata trong ngân hàng.
Chọn một PDF trong thư viện bên trái để thay tài liệu đang mở trong cùng trình đọc; trang và tên tài liệu được cập nhật, bộ lọc quiz chuyển theo tài liệu. HCI Reading Notes hiện hỗ trợ hỏi đáp/dẫn nguồn; hai PDF T06 hỗ trợ đọc và quiz, còn hỏi đáp tài liệu chưa được nối vào backend.

Quiz chỉ hiển thị sau khi chọn tài liệu, topic và có thể lọc thêm source. Mặc định giao diện đang đọc `hci-reading-sample`, tài liệu này không có quiz trong ngân hàng nên app báo rõ; phần hỏi đáp và chọn mức M1/M2/M3 vẫn hoạt động. Chấm điểm chỉ chạy phía FastAPI từ trường `answer` trong `data/quiz-bank.json`; answer key và explanation không được gửi trước khi nộp. Các quiz được đánh dấu luyện tập trong dữ liệu, không dùng làm đánh giá kỹ thuật.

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

FastAPI dùng cùng contract cho quiz; các endpoint công khai được proxy qua Node để frontend vẫn gọi cùng origin `:3000`.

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
npm run check
npm run test:e2e
```

`check` kiểm tra OpenAPI, đối chiếu PDF/metadata, chạy test Node/API/DB/tọa độ và test FastAPI grading/persistence. Test dùng DB tạm; E2E khởi động cả hai dịch vụ với **DB tạm độc lập**, không dùng dữ liệu học trong `data/app.sqlite`.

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

Đây là skeleton có frontend gọi API và DB thật. Câu trả lời đọc hiểu là nội dung mẫu viết sẵn, được chọn theo đoạn nguồn hoặc từ khóa, có ba mức chi tiết; chế độ `mock` không gọi mô hình AI và chưa thực hiện truy xuất RAG. Quiz dùng answer key cố định trong JSON để luyện tập; backend hiện chưa có đăng nhập/phân quyền production, upload tài liệu, tạo quiz tự động hay mô hình thích ứng từ kết quả quiz.
