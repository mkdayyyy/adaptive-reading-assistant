# Đối chiếu T04 với backend FastAPI

Ngày kiểm tra: 27/10/2026. Nhánh: `feat/python-fastapi-backend`. Commit: `b1cab16d4f32f505669c0dfbe87288dcfa1c2376`.

**Kết luận:** Đầu ra T04 tương thích với schema FastAPI, không cần sửa adapter. Đã thử bằng validator và backend thật trong bản checkout riêng, dùng SQLite tạm; chưa nối module vào ứng dụng đang phát triển.

| Thành phần | Kết quả |
| --- | --- |
| `contracts/schemas.json` | Giống từng byte với schema T04 local; phiên bản 1.0.0. |
| `SourceMetadata`, `Source`, `Document`, `Page`, `BoundingBox` | Cấu trúc hiện tại giữ nguyên; 71 nguồn HCI + 77 nguồn DSA qua validator `backend.contracts.validate`. |
| ID nguồn | Chunk dùng `source_id`; API vẫn dùng `Source.id`; adapter đã chuyển đúng. |
| Tọa độ | `bbox={x,y,width,height}`, PDF points, gốc trên trái, chưa xoay; helper frontend không đổi. |
| SQLite | Migration không đổi. Thử lưu/đọc hai tài liệu giữ đúng text, trang và bbox; seed lại cùng metadata không nhân đôi nguồn. |
| HTTP API | GET metadata hai tài liệu đạt. 12 POST chọn nguồn ở M1/M2/M3 giữ nguyên citation. Nguồn thuộc tài liệu khác bị từ chối. |

## Lưu ý khi ghép module

- `bounding_boxes`, `spans`, `original_page_number` là dữ liệu nội bộ T04. Public `Source` chỉ nhận một `bbox` và trang PDF; nhét thêm trường sẽ bị validator từ chối. Giữ dữ liệu chi tiết để bước mở/tô sáng nguồn sử dụng sau.
- `processed/unsupported/error` thuộc kết quả xử lý. Schema metadata hiện chưa có trường trạng thái xử lý; T06 cần quản lý trạng thái upload ở lớp lưu trữ/API thích hợp. Không seed metadata null của PDF scan như tài liệu sẵn sàng.
- Backend hiện chỉ phục vụ `/files/hci-reading-sample.pdf`. Hai URL `/files/hci-the-human.pdf` và `/files/dsa-elementary-sorts.pdf` trả 404. T06/T13 cần đăng ký file thực tế trước khi thử bấm dẫn nguồn end-to-end.
- POST câu hỏi hiện là mock. Các kiểm tra trên xác nhận contract và truyền citation, không đánh giá chất lượng sinh lời giải hay RAG.

## Chạy lại

Dùng Python đã cài `requirements-dev.txt` của nhánh FastAPI. Từ repo có module T04:

```powershell
python scripts/check-fastapi-compatibility.py --backend-root ../tmp/t04-fastapi-reference --results data/processed/t04-release
```

`--backend-root` có thể trỏ vào checkout FastAPI của thành viên khác. Script chỉ đọc checkout, dùng DB tạm và không sửa source/DB thật. Nếu schema thay đổi, kiểm tra sẽ báo cần đối chiếu lại.

Bằng chứng: [fastapi-compatibility.json](../data/processed/t04-release/fastapi-compatibility.json). Schema SHA-256: `9957445a48136f3e61b802e2f2786ca9faf132de8f98e61750f758987caeb74a`.
