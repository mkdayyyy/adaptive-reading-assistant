# Checklist Hiếu chạy T34 trên máy khác

Người nhận kiểm tra: **Hiếu**. Trạng thái: **chưa có xác nhận chạy trên máy khác**. Kết quả tự động của Codex lưu riêng ở `t34/evidence`; không đánh dấu các ô bên dưới bằng kết quả máy tác giả.

Thông tin Hiếu điền:

- Ngày/giờ kiểm tra:
- Hệ điều hành và kiến trúc máy:
- Python / Node / npm:
- Tag đóng gói: `t34-repro-v0.1-rc.1`
- Commit ứng dụng: `aad17152bd9d10924e9fa4fdfee23c7bc5d07870`
- SHA-256 ZIP hoặc commit checkout:
- Tên người xác nhận và máy khác máy tác giả: có/chưa:

| Ca | Thực hiện và kết quả cần thấy | Hiếu đánh dấu | Log/lỗi |
| --- | --- | --- | --- |
| 01 | Clone/giải nén mới, không có .env/DB/venv từ trước | Chưa chạy | |
| 02 | Cài bằng README, pip check và frozen integrity đều đạt | Chưa chạy | |
| 03 | Mock mở PDF được, đổi trang/zoom đúng, có lớp text | Chưa chạy | |
| 04 | Hỏi theo nguồn, bấm citation về đúng trang/highlight | Chưa chạy | |
| 05 | Quiz đúng tài liệu, chấm điểm, nộp lại và lưu lịch sử | Chưa chạy | |
| 06 | PDF mẫu không quiz vẫn đọc/hỏi được | Chưa chạy | |
| 07 | Thích ứng: câu trả lời M1/M2/M3 có nhãn đúng | Chưa chạy | |
| 08 | Quiz/feedback đề nghị có lý do, đồng ý mới đổi mức | Chưa chạy | |
| 09 | Từ chối giữ mức, bật giữ mức không hiện đề nghị mới | Chưa chạy | |
| 10 | Baseline khóa M1, hỏi nhiều lần vẫn M1 | Chưa chạy | |
| 11 | Reload/restart khôi phục PDF, trang, mức, quiz, lịch sử | Chưa chạy | |
| 12 | Reset rehearsal tạo phiên sạch; bản cũ được archive | Chưa chạy | |
| 13 | Key riêng chạy RAG thật, nguồn đúng, thiếu căn cứ không bịa nguồn | Chưa chạy | |
| 14 | Xuất CSV/JSONL đúng dataset rehearsal và release ID | Chưa chạy | |

Mẫu phản hồi nhóm:

“Mình là Hiếu, đã clone/giải nén mới gói … trên máy …, Python …, Node … vào ngày …. Các ca … đạt; ca … chưa đạt với lỗi …. Mình đã kiểm tra cả mock và Gemini thật/chưa chạy Gemini vì …. File xác nhận và log ở ….”

Nếu có sửa sau khi đánh giá, ghi tag/commit mới, phần thay đổi và ca đã retest; không thay kết quả đo của tag T30 ban đầu bằng kết quả bản sửa.
