# Checklist nghiệm thu T25

Bản tích hợp dùng cùng FastAPI và SQLite cho trình đọc, AI, quiz, phiên và policy. Kết quả kiểm thử tự động cần được đọc cùng phạm vi mô phỏng hoặc Gemini thật của từng log.

| Kịch bản | Bằng chứng | Trạng thái |
| --- | --- | --- |
| PDF → hỏi → mở và tô sáng đúng nguồn | Playwright reader, T25 và `evidence/live-browser/m1-source.png` | Đạt cả Gemini thật |
| Quiz → đề nghị → đồng ý → mức mới | `pilot.spec.mjs`, `test_pilot.py` | Đạt |
| Từ chối, giữ mức, xác nhận cũ, biên M1/M3 | Test T22, T25 và adaptation E2E | Đạt |
| Baseline M1 kể cả payload yêu cầu M3 | API test và E2E T25 | Đạt |
| PDF không có quiz vẫn hỏi/feedback | Quiz/adaptation E2E | Đạt |
| Thiếu căn cứ không dựng nguồn | Reader E2E, runner RAG và Playwright live | Đạt cả Gemini thật |
| Selected text và collection nhiều PDF | `PilotRagTests`, `evidence/rag/http-exchanges.json` | Đạt cả Gemini thật |
| Timeout và gửi trùng | API timeout/concurrent replay, E2E mất phản hồi → reload | Đạt |
| Kết quả đã có nhưng chưa lưu sự kiện | `result_ready` recovery API test | Đạt |
| Khôi phục sau tải lại và restart tiến trình | E2E và `evidence/mock/*restart.json` | Đạt |
| Phân biệt người tham gia, phiên và lần gửi lại | E2E đổi người tham gia, user isolation API, CSV/JSONL | Đạt |
| Gemini thật M1/M2/M3 trên cùng app | Runner HTTP và Playwright live; raw provider trong `evidence/gemini-raw` | Đạt; model thực tế `gemini-3.5-flash-lite` |
| Đáp án quiz đã được Bảo rà | `data/quiz-bank.json` | Chờ nhóm xác nhận; bank đang draft |
| Policy T22 dùng trong pilot | `config/adaptation.json` | Cần nhóm chốt ngưỡng 60/80 và chiều đổi mức |

## Kết quả hiện có

- Contract, nguồn PDF, cú pháp và frontend unit đều qua. Sau khi dựng index, backend chạy đủ 123/123 ca, không skip; frontend unit 18/18 ca.
- `npx playwright test`: lần cuối 20/20 ca thành công, dùng server FastAPI thật và SQLite tạm, Q&A mock có ghi nhãn; bao gồm mất phản hồi POST và mất kết nối lúc refresh sau kết quả.
- `scripts/verify-t25-live.py --mode mock`: 19 kiểm tra đạt, có HTTP exchanges, CSV/JSONL, snapshot trước/sau restart trong `evidence/mock`.
- `scripts/verify-t25-live.py --mode rag`: 27 kiểm tra đạt, gồm selected text, collection sang PDF thứ hai, thiếu căn cứ, upload PDF không quiz và khôi phục sau restart. Bằng chứng trong `evidence/rag`.
- `playwright.live.config.mjs`: 1 kịch bản dài đạt trên Gemini thật, đi qua M1 → quiz → đồng ý M2 → feedback → đồng ý M3 → từ chối/giữ mức → baseline M1 → mở lại phiên → thiếu căn cứ. Log CSV/JSONL và ảnh nằm ở `evidence/live-browser`.
- Có 10 lượt generation thật, model thực tế do provider trả về là `gemini-3.5-flash-lite`. Raw request không chứa credential và raw response nằm ở `evidence/gemini-raw`.
- `PilotRagTests`: dựng index từ PDF thực bằng embedder kiểm soát, chạy processing/retrieval/generation thật với model transport giả lập. Kết quả này không chứng minh chất lượng hoặc khả dụng của Gemini.

Phần tích hợp kỹ thuật đã qua các ca trên. Nhóm cần xác nhận đáp án quiz và policy trước khi xác nhận sẵn sàng pilot; đây là hai mục đầu vào còn mở, không được coi là đã nghiệm thu từ kết quả chạy tự động.

## Câu hỏi cần trao đổi trong nhóm

“Bảo ơi, bên mình đã ghép quiz và đổi mức vào cùng app. Bank vẫn ghi chờ rà đáp án, bạn xác nhận giúp 8 câu HCI và 4 câu DSA nhé. Nếu có câu cần sửa, gửi mình ID câu để cập nhật rồi chạy lại.”

“Mọi người chốt giúp mình ngưỡng đang dùng nhé: quiz dưới 60% thì tăng hỗ trợ một mức, từ 80% thì giảm; phản hồi chưa hiểu/đã hiểu cũng tăng/giảm một mức. Đề nghị chỉ áp dụng sau khi người dùng đồng ý. Mình cần xác nhận cấu hình này trước pilot.”

“Hiếu thử giúp mình luồng mở nguồn, quiz rồi đồng ý/từ chối/giữ mức trên bản T25 nhé. Nhờ bạn kiểm tra thêm tải lại có về đúng trang và mức cũ không; có lỗi thì gửi mã phiên, thao tác cuối và ảnh màn hình để mình đối chiếu log.”
