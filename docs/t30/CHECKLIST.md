# Checklist bản ứng viên T30

Trạng thái: chờ đầu vào T24/T28 và xác nhận phiên chạy nhóm; chưa mở T32/T35. Các kiểm thử kỹ thuật bên dưới dùng dữ liệu rehearsal riêng.

| Nội dung | Bằng chứng | Trạng thái |
| --- | --- | --- |
| Ghép T25 và T26 | Base T25 `262bfb1`, T26 `f571767` | Đã ghép |
| Reload nhanh vẫn đúng trang | `t30.spec.mjs`, tái hiện trước sửa trang 1 thay vì 2 | Đã sửa và qua test |
| Timeout với operation ID tối đa | `test_pilot.py`, trước sửa kẹt result_ready | Đã sửa và qua test |
| Feedback sai kiểu | `test_pilot.py`, trước sửa SQLite binding 500 | Đã sửa, trả 422 |
| PDF, nguồn/highlight, quiz, ba mức | T25/T26/T30 E2E | 33 ca qua |
| Đồng ý, từ chối, giữ mức, baseline M1, khôi phục | Backend và E2E | Qua |
| Regression backend và khóa cấu hình/dataset | `npm-check.txt` | 131 ca qua, không skip |
| Frontend unit/contract/PDF/cú pháp | `npm-check.txt` | Qua |
| Gemini thật, selected text, collection, thiếu căn cứ và restart | HTTP và browser live | Xem báo cáo cuối trong evidence |
| Model/prompt/PDF/index được cố định | Manifest và runtime ZIP | Có snapshot/hash và installer |
| Log rehearsal tách nghiên cứu | CSV/JSONL dataset/run/release, data/rehearsal và data/research | Đã kiểm thử |
| Đáp án quiz và policy 60/80 | Xác nhận của người dùng ngày 28/11/2026 | Đã ghi nhận |
| Đối chiếu đầy đủ lỗi pilot T28 | Tệp T28 chưa tìm thấy | Chưa đủ đầu vào |
| Biểu mẫu, bảng tính và cách tính chỉ số T24 | Tệp T24 chưa tìm thấy | Chưa đủ đầu vào |
| Quân cùng nhóm chạy một phiên và đối chiếu T24/log | Chưa có biên bản/xác nhận | Chưa thực hiện xác nhận nhóm |
| Cho phép T32/T35 | `research-release.py check --ready` | Chưa đạt cổng bàn giao |

Không coi phiên tự động Gemini là phiên do Quân và nhóm đã nghiệm thu. Không coi các ca kỹ thuật mới tự phát hiện là toàn bộ lỗi pilot T28.
