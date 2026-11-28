# T26 – Bộ kiểm tra hồi quy trên trình duyệt

Trên nhánh T30, các bước chạy và kết quả dưới đây được giữ làm lịch sử T26. Ca R6-1 đã đối chiếu với T25: reload khôi phục đề nghị chưa xác nhận, mức chưa đổi; ca R7-1 chặn phản hồi operation thay vì API cũ. Kết quả mới xem [T30](T30.md) và [checklist](t30/CHECKLIST.md).

Chạy lại sau mỗi lần tích hợp hoặc sửa lỗi. Bộ kiểm tra dùng Playwright, server FastAPI thật ở chế độ `API_MODE=mock`, và cơ sở dữ liệu SQLite tạm (không đụng DB của người dùng).

## Cách chạy

```
npm.cmd install                       # lần đầu
npx.cmd playwright test               # toàn bộ 27 ca E2E (~1 phút)
npx.cmd playwright test -g BLOCKING   # chỉ các ca chặn luồng mới của T26
npx.cmd playwright test tests/e2e/regression.spec.mjs   # file T26
npm.cmd test                          # unit + API (63 test)
node scripts/generate-openapi.mjs --check
```

Playwright tự khởi động server ở cổng 4173 (`tests/e2e/server-setup.mjs`) và dùng Edge/Chrome có sẵn (hoặc `PLAYWRIGHT_EXECUTABLE_PATH`). Khi lỗi, ảnh chụp và trace nằm ở `tmp/playwright-results/`.

Ghi kết quả: `docs/evidence/t26-run.txt` (lượt chạy hiện tại). Với lượt mới, chạy lệnh ở mục "Ghi evidence" bên dưới và đưa kết quả vào bảng cuối tài liệu.

## Dữ liệu mẫu (fixtures)

| Fixture | Nội dung | Dùng cho |
|---|---|---|
| `hci-reading-sample` | PDF 2 trang tự soạn, 4 nguồn `s1-visibility`, `s2-feedback`, `s3-control`, `s4-adaptation` (`data/source-metadata.json`) | mở PDF, dẫn nguồn, zoom, mobile, mức giải thích |
| `dsa-elementary-sorts` | PDF 16 trang, 4 câu quiz `QUIZ-DSA-*` | quiz theo đoạn nguồn, đối chiếu trang |
| `hci-the-human` | PDF 40 trang, 8 câu quiz `QUIZ-HCI-*` (`data/quiz-bank.json`) | quiz theo chủ đề, đổi tài liệu, lưu điểm |
| API mock | câu trả lời cố định theo từ khóa, câu ngoài phạm vi trả `unsupported` | mọi ca hỏi đáp |
| `page.route(...)` | chặn/trì hoãn/giả lập phản hồi | ca muộn (R7), lỗi server quiz, tài liệu có quiz (T23-4b) |

Lưu ý: DB E2E dùng chung cho mọi spec trong một lượt chạy, nên ca đếm lịch sử quiz so sánh trước/sau thay vì giá trị tuyệt đối.

## Phân loại

- **BLOCKING**: lỗi ở ca này làm hỏng luồng chính (không đọc được PDF, sai trang/ô nguồn, mất điểm, đổi mức ngoài ý muốn). Phải xanh trước khi tích hợp.
- **MOCK**: chỉ kiểm chứng với dữ liệu mẫu/API mock (nội dung câu trả lời, văn bản "chưa đủ bằng chứng", chặn mạng giả lập). Phải chạy lại và xem lại kỳ vọng khi nối API thật (LLM/retrieval thật).

## Ma trận ca kiểm tra

| ID | Luồng | Các bước và kết quả mong đợi | Loại | Test |
|---|---|---|---|---|
| R1-1 | Mở PDF | Mở trang chủ. Canvas có nét chữ (không trắng), lớp text có `span` và chứa "Visibility", không có lỗi JS | BLOCKING | `regression.spec` R1-1 |
| R1-2 | Mở PDF | Trang 1: nút trước bị khóa. Bấm sau, hiện 2/2, nút sau bị khóa. Bấm trước về 1 | BLOCKING | R1-2 |
| R1-3 | Mở PDF | Đổi tài liệu: về trang 1, tổng trang đúng (2, 16, 40), liên kết "Mở PDF" trỏ đúng tệp | BLOCKING | R1-3 |
| R2-1 | Dẫn nguồn | Hỏi, bấm nút trích dẫn khi đang ở trang khác: cuộn về trang chứa nguồn, chỉ một nguồn được tô sáng | BLOCKING | R2-1 |
| R2-2 | Dẫn nguồn | Bấm từng trích dẫn: đúng trang, bounding box đúng tỷ lệ khung nhìn PDF (sai số <1px) | BLOCKING | `reader.spec` "all four citations…" |
| R2-3 | Dẫn nguồn | Hỏi ngoài tài liệu: có thông báo thiếu căn cứ, không có nút trích dẫn, không còn ô tô sáng cũ | MOCK | R2-2, `reader.spec` "feedback requires…" |
| R3-1 | Zoom | Thu nhỏ còn 75% (nút khóa), phóng to tối đa 200% (nút khóa), "Vừa trang" về 100% và độ rộng canvas như ban đầu | BLOCKING | R3-1 |
| R3-2 | Zoom | Phóng to 125%: canvas rộng hơn, bounding box co giãn theo tỷ lệ | BLOCKING | `reader.spec` "all four citations…" |
| R3-3 | Zoom/mobile | Màn 390px: không tràn ngang, lớp text khớp canvas, ô nguồn trên cả 2 trang đúng vị trí | BLOCKING | R3-2, `reader.spec` "narrow mobile" |
| R4-1 | Quiz | Chọn tài liệu, tải quiz theo chủ đề, chọn đáp án, nộp: có điểm, lịch sử tăng 1; tải lại trang thì lịch sử và điểm vẫn còn | BLOCKING | R4-1 |
| R4-2 | Quiz | Quiz theo đúng tài liệu đang mở; PDF không có quiz ẩn khung quiz, hỏi đáp vẫn chạy | BLOCKING | `quiz.spec` "quiz follows the document…" |
| R4-3 | Quiz | Nộp thiếu đáp án báo lỗi; nộp chấm đúng/sai, hiện giải thích; "Mở nguồn" đến đúng trang và tô sáng đoạn | BLOCKING | `quiz.spec` "submit grades…", "quiz opens and highlights…" |
| R4-4 | Quiz | Điểm còn sau khi khởi động lại server | BLOCKING | `quiz.spec` "quiz scores stay…" |
| R4-5 | Quiz | Server trả 404 khi nộp: báo lỗi, không thêm lịch sử giả | MOCK | `quiz.spec` "submit grades…" (đoạn cuối) |
| R5-1 | Mức + Giữ mức | Chọn M1/M2/M3: mô tả đổi, nhãn câu trả lời đúng mức | BLOCKING | `adaptation.spec` T23-1 |
| R5-2 | Mức + Giữ mức | Bật/tắt "Giữ mức" ảnh hưởng đề nghị; trạng thái lưu vào `localStorage` | BLOCKING | T23-2 |
| R5-3 | Mức + Giữ mức | Chọn M3 và bật giữ mức, tải lại trang: vẫn M3 và nút đang bật; tắt rồi tải lại: nút tắt | BLOCKING | R5-1 |
| R6-1 | Đề nghị đổi mức | "Chưa hiểu": hiện khung đề nghị kèm lý do, mức chưa đổi; "Đồng ý" mới đổi, câu trả lời cũ giữ nhãn cũ | BLOCKING | T23-3a |
| R6-2 | Đề nghị đổi mức | "Từ chối": khung đóng, giữ mức, có thông báo | BLOCKING | T23-3b |
| R6-3 | Đề nghị đổi mức | Hiểu ở M3 đề nghị M2; hiểu ở M1 không đề nghị | BLOCKING | T23-3c |
| R6-4 | Đề nghị đổi mức | Chưa xác nhận mà tải lại trang: mức giữ nguyên, khung đề nghị không tự hiện lại | BLOCKING | R6-1 |
| R6-5 | Đề nghị đổi mức | Lý do nêu "chưa có quiz" chỉ khi tài liệu không có quiz | MOCK | T23-4, T23-4b |
| R7-1 | Đến muộn | Đang chờ trả lời: nút hỏi khóa (không gửi chồng). Đổi mức lúc chờ, câu trả lời về vẫn mang nhãn mức đã gửi | MOCK | R7-1, T23-5a |
| R7-2 | Đến muộn | Phản hồi "chưa hiểu" của câu cũ về sau khi đã hỏi câu mới: không hiện đề nghị, nhãn và mức của câu mới giữ nguyên | MOCK | T23-5b |

ID ở cột đầu là mã ca của tài liệu. Cột Test ghi tiêu đề test thực thi; mã `R*-*` trong cột này là mã trong tiêu đề test của `regression.spec.mjs`, có thể khác mã ca. Tên `T23-*` nằm trong `tests/e2e/adaptation.spec.mjs`.

## Ghi evidence

```
npx.cmd playwright test --reporter=list > docs/evidence/t26-run.txt
```

## Kết quả lượt thử (nhánh `feat/t26-browser-regression`, nền T23 `e05e797`)

Chi tiết: `docs/evidence/t26-run.txt`.

| Lệnh | Kết quả |
|---|---|
| `npx.cmd playwright test` | 27 passed (16 ca có sẵn + 11 ca mới của T26) |
| `npm.cmd test` | 63 test OK, 10 skipped (các ca bỏ qua do contract hiện tại) |
| `node scripts/generate-openapi.mjs --check` | exit 0 |

## Vấn đề đã biết

- `quiz.spec.mjs` "submit grades, explains with a source link…" không ổn định. Lượt đầu của T26 nó fail ở bước nộp lại quiz sau "Làm lại quiz này" (không thấy `quiz-score`, `1/1`), lượt sau pass với cùng mã nguồn. T23 cũng ghi nhận lỗi này. Chưa tìm nguyên nhân gốc, nên coi là rủi ro cần điều tra nếu lặp lại. Khi fail, xem `tmp/playwright-results/…/trace.zip`.
- R7-2 chỉ kiểm tra được qua T23-5b vì giao diện chỉ giữ một câu trả lời hiện hành. R7-1 xác nhận không gửi được hai câu chồng nhau.
