# Kết quả kỹ thuật T34

Gói cuối đã được giải nén và cài trong một thư mục trắng có dấu/khoảng trắng, dùng .venv riêng không bật system-site-packages. Tất cả 37 dependency đã khớp lock; ba module được import từ chính bản giải nén. pip check, npm ci, nạp 17 file runtime và kiểm tra release T30 đều đạt.

Mã ứng dụng vẫn là T30 aad1715, release 84da29fe…b983. Kiểm thử: 131 backend, 18 frontend, 4 đóng gói, 33 trình duyệt ở lượt cuối; thêm một kịch bản Gemini thật qua launcher README đi qua M1/M2/M3, nguồn, quiz, baseline và restore. Reset thực tế giữ bản DB cũ ở archive và không tạo data/research.

Lượt trình duyệt đầu có 32/33 ca đạt: đổi giữ mức trong lúc feedback còn ghi nhận gây REVISION_CONFLICT. Ca đó chạy riêng ba lần và bộ đầy đủ cuối đều qua; không sửa app T30 hoặc xóa ghi nhận này. PKG-01 thiếu pyproject của hai module đã được sửa trong gói; CLI Ctrl+C cũng được cải thiện trong wrapper T34.

Đây là kiểm tra môi trường sạch trên máy tác giả. Hiếu chưa xác nhận chạy trên máy khác; checklist bên ngoài vẫn để trống. T30 vẫn là ứng viên chờ T24/T28 và đối chiếu nhóm. Không coi kết quả tự động này là nghiệm thu T34 đầy đủ hoặc nghiệm thu bản nghiên cứu.
