# Tài nguyên phục vụ đóng gói T34

Kiểm tra ngày 04/12/2026 trên GitHub, local và Google Drive đã kết nối. Bộ mã đóng gói dựa trên T30 ứng viên hiện có; chưa tìm thấy bản T30 nghiệm thu mới hơn hoặc tệp bàn giao T24/T28 qua các lượt tìm này.

| Tài nguyên | Nguồn/định danh | Dùng trong T34 |
| --- | --- | --- |
| Mã tích hợp T30 | Tag `t30-research-rc.1`, commit `aad1715` | Giữ nguyên mã/hash của bản ứng dụng |
| Manifest model/prompt/policy/tài liệu | `config/research-manifest.json`, release `84da29fe…b983` | Kiểm tra sai khác sau cài |
| npm lock | `package-lock.json` | `npm ci` |
| Python đã dùng kiểm chứng | Môi trường T30, 37 distribution bên ngoài | Ghim trong `t34/requirements.lock.txt`; không kèm đường dẫn editable tuyệt đối |
| Bootstrap build | `t34/bootstrap.lock.txt` | Ghim pip/setuptools/wheel để build package nội bộ |
| PDF mẫu được phép chia sẻ | `data/hci-reading-sample.pdf`, self_authored, CC0-1.0 | Mẫu đọc/hỏi và ca không quiz |
| PDF The Human và Elementary Sorts | `data/documents/`, metadata ghi dùng học tập nội bộ | Trong gói nội bộ cho thành viên nhóm; chưa có căn cứ phát hành slide công khai |
| Runtime/index cố định | `vendor/t30-runtime.zip`, 17 file, SHA-256 `b79784a128d0f4832998a2fdd74e2bcfc22f4d91c07fcea29669eccbd7c5360e` | Nạp không gọi lại embeddings |
| Gemini key | Chỉ có cấu hình local của người dùng | Không đóng gói; Hiếu cấu hình key riêng |
| Bằng chứng T30 dạng tổng hợp | Ba báo cáo được handoff tham chiếu | Giữ checksum và trạng thái bàn giao; không chép log phiên/DB |
| T24, T28, T30 đã nghiệm thu | Chưa tìm thấy bàn giao phù hợp trong tài nguyên đọc được | Giữ trạng thái ứng viên; không tự xác nhận T32/T35 |
| Kiểm tra máy khác | Hiếu được người dùng chỉ định | Chờ Hiếu chạy và điền checklist |

Drive tìm thấy tài liệu lớp nhưng không có bàn giao kỹ thuật phù hợp cho T24/T28/T30/T34 theo các tên/định danh đã tìm. Không đưa danh sách lớp, bảng khảo sát khác, mã SV hay ngày sinh vào source hoặc ZIP.

ZIP chỉ lấy danh sách nguồn từ manifest T30, các báo cáo tổng hợp cần thiết và công cụ T34. `.env` thật, DB, upload, browser storage, raw session logs, evidence lịch sử có định danh và thư mục nghiên cứu/chạy thử đều bị loại. Gói này là source chạy được sau cài dependencies, không phải gói cài offline đầy đủ và không phải giấy phép phát hành công khai toàn bộ tài liệu học phần.
