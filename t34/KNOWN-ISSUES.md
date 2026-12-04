# Ghi nhận khi kiểm tra gói T34

Mã ứng dụng vẫn là T30 `aad1715`. Các ghi nhận dưới đây tách lỗi đóng gói khỏi hành vi có sẵn của bản ứng dụng.

| Mã | Ghi nhận | Xử lý/trạng thái |
| --- | --- | --- |
| PKG-01 | ZIP đầu thiếu `retrieval/pyproject.toml` và `generation/pyproject.toml`; pip không cài được package editable | Bổ sung đúng hai file từ commit T30, kiểm tra hash trong source supplement và test đủ ba build descriptor; cài mới từ ZIP sửa đã đạt |
| CLI-01 | Dừng launcher bằng Ctrl+C làm wrapper in traceback dù server đã shutdown đúng | Wrapper T34 bắt KeyboardInterrupt và báo dừng, không thay backend |
| APP-01 | Lượt regression đầu trên máy tác giả: 32/33 ca qua. Ca T23-2 bấm bỏ giữ mức khi feedback còn lưu, POST adaptation nhận 409 `REVISION_CONFLICT`, nút vẫn giữ mức | Giữ nguyên T30; ghi trace/kết quả và kiểm tra lại. Chờ nút feedback được bật lại sau khi lưu rồi mới đổi giữ mức; gặp conflict thì xem mức hiện tại và thao tác lại. Không coi lỗi này đã sửa trong T34 |

APP-01 là ghi nhận kỹ thuật từ lượt chạy tự động, không phải kết quả của Hiếu trên máy khác. Kết quả chạy lại ghi riêng trong `t34/evidence`; một lượt qua không xóa bằng chứng lượt lỗi. Nếu nhóm cần sửa hành vi đồng thời này trước đo, tạo phiên bản ứng dụng mới và retest, không ghi đè tag T30 cũ.
