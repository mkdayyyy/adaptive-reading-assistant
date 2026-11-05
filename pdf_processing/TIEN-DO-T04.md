# Tiến độ T04 — Trần Quốc Bảo

Ngày cập nhật: 27/10/2026. Phiên bản xử lý: 1.1.0.

**Đã hoàn thành bước 1–4:**

- Rà 40/40 chunk có cảnh báo trên 19 trang PDF; giữ nguyên các từ/box nguồn, nhóm lại vùng/cột và đánh dấu đoạn chỉ dùng cùng ngữ cảnh.
- Sửa nhầm lẫn giữa ghi chú bên cạnh và phần thân, giữa hai cột bảng; bullet không còn bị nhận thành tiêu đề.
- Xử lý 56 trang: 71 đoạn HCI + 77 đoạn DSA = **148 đoạn**. Trong đó 63 ứng viên truy xuất độc lập, 85 đoạn chỉ làm ngữ cảnh.
- **21 kiểm tra tự động đạt**; kiểm tra lại 3.354 box từ và 573 box dòng với PDF gốc. Scan trả unsupported, file lỗi trả error.
- 148 nguồn qua validator FastAPI; SQLite roundtrip và 12 lượt API chọn nguồn đạt. Không sửa public schema T03.
- Module, dependencies, tests và tài liệu đã push lên nhánh GitHub **feat/t04-pdf-processing**, nền FastAPI commit **b1cab16**.
- Đã chuẩn bị báo cáo ngắn và ZIP gồm code, dữ liệu, bảng rà và bằng chứng kiểm tra; không có khóa API/môi trường ảo/lịch sử không liên quan.

**Phần phối hợp tiếp theo:** T06 nối upload/status, lưu snapshot và phục vụ hai PDF thật; T13 kiểm tra mở/tô sáng nguồn, zoom và xoay trên giao diện. Chưa ghi các phần này là đã tích hợp.

Hướng dẫn: [README](README.md). Dữ liệu release: [summary](../data/processed/t04-release/summary.json), [rà chunk](../data/processed/t04-release/chunk-review.json), [kiểm tra vị trí](../data/processed/t04-release/verification.json), [đối chiếu FastAPI](../data/processed/t04-release/fastapi-compatibility.json).

Nhánh đã push: [feat/t04-pdf-processing](https://github.com/mkdayyyy/adaptive-reading-assistant/tree/feat/t04-pdf-processing). Phần module và bàn giao T04 đã đủ; nhóm cần review/merge nhánh trước khi tích hợp T06/T13.
