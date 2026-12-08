# Checklist Hiếu chạy T34 trên máy khác

Người nhận kiểm tra: **Hiếu**. Trạng thái: **ca 01-13 đạt trên Windows 10.0.26200 x64; ca 14 chưa chạy; người xác nhận: Lê Trung Hiếu**. Kết quả tự động của Codex lưu riêng ở `t34/evidence`; không đánh dấu các ô bên dưới bằng kết quả máy tác giả.

Thông tin Hiếu điền:

- Ngày/giờ kiểm tra: 2026-12-08
- Hệ điều hành và kiến trúc máy: Windows 10.0.26200, x64
- Python / Node / npm: 3.12.10 / 24.19.0 (portable) / 11.17.0
- Tag đóng gói: `t34-repro-v0.1-rc.1`
- Commit ứng dụng: `aad17152bd9d10924e9fa4fdfee23c7bc5d07870`
- SHA-256 ZIP hoặc commit checkout: clone tag, commit gói `1f6a026ed360b9eee1f182059169944825ff8847` (không dùng ZIP)
- Tên người xác nhận và máy khác máy tác giả: Lê Trung Hiếu / có

| Ca | Thực hiện và kết quả cần thấy | Hiếu đánh dấu | Log/lỗi |
| --- | --- | --- | --- |
| 01 | Clone/giải nén mới, không có .env/DB/venv từ trước | Đạt | Người chạy báo đạt (thử tay) |
| 02 | Cài bằng README, pip check và frozen integrity đều đạt | Đạt | Người chạy báo đạt (thử tay) |
| 03 | Mock mở PDF được, đổi trang/zoom đúng, có lớp text | Đạt | Người chạy báo đạt (thử tay) |
| 04 | Hỏi theo nguồn, bấm citation về đúng trang/highlight | Đạt | Người chạy báo đạt (thử tay) |
| 05 | Quiz đúng tài liệu, chấm điểm, nộp lại và lưu lịch sử | Đạt | Người chạy báo đạt (thử tay) |
| 06 | PDF mẫu không quiz vẫn đọc/hỏi được | Đạt | Người chạy báo đạt (thử tay) |
| 07 | Thích ứng: câu trả lời M1/M2/M3 có nhãn đúng | Đạt | Người chạy báo đạt (thử tay) |
| 08 | Quiz/feedback đề nghị có lý do, đồng ý mới đổi mức | Đạt | Người chạy báo đạt (thử tay) |
| 09 | Từ chối giữ mức, bật giữ mức không hiện đề nghị mới | Đạt | Người chạy báo đạt (thử tay) |
| 10 | Baseline khóa M1, hỏi nhiều lần vẫn M1 | Đạt | Người chạy báo đạt (thử tay) |
| 11 | Reload/restart khôi phục PDF, trang, mức, quiz, lịch sử | Đạt | Người chạy báo đạt (thử tay) |
| 12 | Reset rehearsal tạo phiên sạch; bản cũ được archive | Đạt | Người chạy báo đạt (thử tay) |
| 13 | Key riêng chạy RAG thật, nguồn đúng, thiếu căn cứ không bịa nguồn | Đạt | Người chạy báo đạt (thử tay) |
| 14 | Xuất CSV/JSONL đúng dataset rehearsal và release ID | Chưa chạy | Chưa thử nút xuất |

Mẫu phản hồi nhóm:

“Mình là Hiếu, đã clone/giải nén mới gói … trên máy …, Python …, Node … vào ngày …. Các ca … đạt; ca … chưa đạt với lỗi …. Mình đã kiểm tra cả mock và Gemini thật/chưa chạy Gemini vì …. File xác nhận và log ở ….”

Nếu có sửa sau khi đánh giá, ghi tag/commit mới, phần thay đổi và ca đã retest; không thay kết quả đo của tag T30 ban đầu bằng kết quả bản sửa.
