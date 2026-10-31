# Báo cáo T09.a — Chỉ mục và cấu hình truy xuất cơ sở

**Trạng thái:** Hoàn thành module, index và kiểm tra cơ sở cho một PDF HCI.

**Bản source trên GitHub:** package nằm tại `retrieval/`; kết quả kiểm tra rút gọn nằm trong `reports/`, cấu hình tham chiếu tại `config/hci-v1.json`. Các đường dẫn dữ liệu/index/evaluation bên dưới mô tả gói ZIP bàn giao; xem README để khôi phục runtime vào checkout.

## Kết quả

| Hạng mục | Kết quả thực tế |
| --- | --- |
| Tài liệu | The Human, `hci-the-human`, 40 trang |
| Snapshot | T04 phiên bản xử lý 1.1.0; giữ nguyên text, source ID và tọa độ |
| Chunks | 71 đoạn: 41 ứng viên truy xuất độc lập, 30 đoạn dùng cùng ngữ cảnh |
| Index | 41 vector thật, mỗi vector 3072 chiều; 41 lượt embedding tài liệu thành công, không có lượt lỗi |
| Truy vấn thử | DEV-01 của dev T02 v0.2.0; một lượt embedding câu hỏi thật |
| Truy xuất | Cosine similarity, top 5, trong tài liệu được chọn |
| Đối chiếu nguồn | Trang 4, hạng 4; tìm thấy đủ cả hai quote chuẩn trong nguyên văn chunk |
| Kiểm thử offline | 15/15 kiểm tra đạt; dữ liệu tổng hợp chỉ dùng kiểm tra logic |
| Tải lại/phát lại | Tải index từ đĩa; phát lại truy vấn từ cache không có API key, 0 lượt gọi mạng, top 5 giữ nguyên |
| Tính toàn vẹn | Hash PDF/snapshot/index đúng; 41 vector khớp raw response; 41 kiểm tra cosine tự thân đạt |

Kết quả DEV-01 đạt Hit@5 cho một câu smoke. Nguồn đúng đứng hạng 4; kết quả đầu tiên ở trang 9 chưa chứa hai giai đoạn được hỏi. Chưa áp dụng sửa cấu hình/rerank theo kết quả này. Đây chưa phải phép đo 16 câu của T09.b.

## Nội dung bàn giao

- Code lấy từ [nhánh T09.a trên GitHub](https://github.com/mkdayyyy/adaptive-reading-assistant/tree/feat/t09a-rag/retrieval); không đóng kèm code trong ZIP.
- `data/hci-the-human/`: PDF gốc, chunks và source metadata nhất quán của T04.
- `index/hci-v1/`: cấu hình, vector, metadata và các request/response kỹ thuật.
- `evaluation/smoke-dev01/`: response truy xuất thật, đối chiếu quote và request embedding câu hỏi.
- `evaluation/verification.json`, `evaluation/unit-tests.json`, `evaluation/unit-tests.txt`: bằng chứng xác minh.
- `HUONG-DAN.md`: link code GitHub, cách dùng dữ liệu và xác minh bàn giao.
- `SHA256SUMS.json`: hash các file trong gói, được tạo khi đóng gói.

Kết quả retrieve có text, source ID, document ID, file/PDF URL, trang, điểm cosine và tọa độ. Các đoạn chỉ làm ngữ cảnh giữ ID riêng và không tính thêm thành kết quả top 5. Cấu hình kỹ thuật ghi rõ model, số chiều, template embedding và hash nguồn để có thể chạy lại. Khóa truy cập không nằm trong gói.

## Tiếp nhận cho T13.a

Khởi tạo `Retriever` một lần với `index/hci-v1`, đặt API key qua môi trường rồi gọi `.retrieve(...)`. T13 dùng các đoạn trả về làm context và kiểm tra source ID/quote khi sinh M1. Không cần chờ T09.b để bắt đầu tích hợp.

Backend cần nạp `source-metadata.json` và phục vụ PDF tại `/files/hci-the-human.pdf`; module độc lập này chưa đăng ký route hoặc cập nhật dữ liệu FastAPI. Tọa độ theo PDF points, gốc trên trái của trang chưa xoay; phía viewer xử lý zoom/xoay.

## Giới hạn và việc chuyển sang T09.b

1. Mới có một tài liệu HCI; DSA chưa nằm trong index đợt a.
2. Chưa đo Hit@5 trên 16 câu dev đủ căn cứ; chưa kết luận đạt mục tiêu 14/16. T09.b cần lưu bảng kết quả từng câu và lỗi theo môn.
3. Thứ hạng của câu smoke cho thấy nguồn đúng có thể không đứng đầu. Cosine score không phải độ tin cậy của đáp án và không dùng để tự khẳng định đủ căn cứ.
4. Các chunk hình/công thức/nhãn chỉ giữ nội dung đã trích và cảnh báo T04; chưa có OCR hoặc diễn giải hình.
5. Chỉ kiểm tra một client; chưa kiểm thử quota đồng thời, tải lớn hoặc độ trễ đầu cuối của ứng dụng.

Holdout không được đọc, gửi đi hoặc dùng để chỉnh cấu hình trong đợt này. Bộ T02/T04 gốc được giữ nguyên. Thời điểm chạy kỹ thuật trong JSON được giữ nguyên để đối chiếu.
