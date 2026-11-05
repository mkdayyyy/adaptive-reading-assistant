# T04 - PDF processing

Module Python độc lập; không cần backend, DB, API key hoặc gọi dịch vụ bên ngoài.

```powershell
python -m pip install -r requirements-dev.txt
python -m pdf_processing --manifest ../t03-bao/data/source-manifest.json --out data/processed/t04-run-01
python -m unittest discover -s tests/pdf_processing -p "test_*.py" -v
python scripts/verify-pdf-processing.py --manifest ../t03-bao/data/source-manifest.json --results data/processed/t04-run-01
```

Bộ tài liệu T03 nằm cạnh repo tại `../t03-bao/data/`; đổi `--manifest` nếu lưu ở vị trí khác. Lệnh xác minh đối chiếu box với PDF HCI/DSA chưa xoay; kiểm tra trang xoay nằm trong bộ unit test. Thêm `--visual-dir data/processed/t04-run-01/source-previews` để lưu ảnh đánh dấu (đỏ: vùng bao chunk, xanh: dòng).

Một file bất kỳ:

```powershell
python -m pdf_processing --pdf path/to/document.pdf --out data/processed/my-document
```

`--out` phải là thư mục mới. Không ghi đè bản cũ. Với `--pdf`, có thể truyền `--document-id`, `--title`, `--original-start` và `--provenance path.json`. Không có provenance thì vẫn xuất chunks, nhưng không tự tạo tác giả/giấy phép để xuất SourceMetadata.

## Đầu ra và tích hợp

Mỗi tài liệu có:

- `processing.json`: status, tài liệu, trang, text đã bỏ glyph trùng, cảnh báo và chunks.
- `chunks.json`: `source_id`, `document_id`, `document_sha256`, `page_number`, `original_page_number`, `text`, `section`, `bbox`, `bounding_boxes` và `spans` theo dòng/từ.
- `source-metadata.json`: đúng shape `SourceMetadata` của `contracts/schemas.json`; null nếu unsupported/error hoặc chưa cung cấp provenance. Adapter đổi `source_id` thành `Source.id`, không thêm trường nội bộ vào Source.

Trạng thái `processed` chỉ xác nhận trích/chia đoạn, chưa tạo embedding/index. T06 có thể gọi `process_pdf()` và lưu kết quả; T07 dùng chunks để truy xuất; T13 dùng ID/trang/box để mở nguồn. Hàm `resolve_source(result, source_id)` chỉ tìm trong đúng tài liệu. URL `/files/<document_id>.pdf` là hợp đồng phục vụ file, module này chưa đăng ký route hay nhập dữ liệu vào backend.

```python
from pdf_processing import process_pdf, to_source_metadata

result = process_pdf("lecture.pdf")
if result.status == "processed":
    chunks = result.chunks
    # to_source_metadata(result, explicit_provenance)
else:
    error = result.error
```

## Quy tắc nguồn

- Trang vật lý bắt đầu từ 1; ánh xạ trang DSA lấy từ manifest, không dùng số slide in thay số trang PDF.
- `bbox` là vùng bao; `bounding_boxes`/`spans` giữ vùng từng dòng. Tọa độ là PDF points, gốc trên trái của MediaBox chưa xoay. Không lưu pixel hoặc tọa độ chuẩn hóa.
- Trang xoay được đưa về hướng gốc trong bộ nhớ để trích; file PDF đầu vào không bị sửa. `Page.rotation` vẫn giữ góc xoay thật để viewer xử lý.
- Source ID có hash nội dung tài liệu, document ID, phiên bản xử lý, ánh xạ trang, phiên bản extractor và cấu hình; cùng đầu vào/cấu hình cho cùng ID. Đổi PDF/cấu hình tạo ID khác. Tên file không quyết định ID.
- Chunk không vượt trang; ngắt tại vùng cách xa nhau, ưu tiên ranh giới dòng, mặc định tối đa 1000 ký tự và overlap 1 dòng. Từ đơn dài hơn giới hạn được giữ nguyên box và có cảnh báo.
- Tiêu đề giữ trong `section` kèm box riêng; không ghép chữ tiêu đề vào quote của phần thân. Chân trang lặp giữ ở metadata trang, không dùng làm nội dung chunk.
- Chuẩn hóa khoảng trắng và bỏ glyph đè trùng, không tự sửa công thức, dịch hoặc đoán chữ trong hình. Text/bbox đều có thể đối chiếu PDF gốc.

## Trường hợp chưa hỗ trợ

- PDF scan, hoặc PDF trộn trang chữ và trang ảnh không có chữ: `unsupported`, mã `PDF_SCAN_REQUIRES_OCR`, nêu trang cần OCR và không xuất chunks/SourceMetadata sẵn sàng.
- PDF trắng không có chữ: unsupported. File hỏng/không tồn tại/hash sai: error.
- PDF mã hóa, MediaBox có gốc khác (0,0), UserUnit khác 1 hoặc vượt giới hạn tài nguyên: unsupported kèm lý do.
- Có hình/sơ đồ trên trang có chữ không có nghĩa hình đã được hiểu; cảnh báo trang ít chữ và hình được lưu riêng. Không hứa phục hồi đúng cấu trúc công thức/code hoặc đọc mọi bố cục nhiều cột.

Giới hạn mặc định 5 MB/file, 100 trang; cấu hình `ChunkConfig` cho phép bên upload đặt giới hạn. Chưa triển khai OCR, embedding/RAG hoặc nối upload/lưu dữ liệu vào luồng ứng dụng.

Đã đối chiếu nhánh `feat/python-fastapi-backend` tại commit `b1cab16d4f32f505669c0dfbe87288dcfa1c2376`: schema không đổi so với skeleton local. Cả 148 nguồn qua validator của backend; lưu/đọc SQLite và 12 lượt API chọn nguồn giữ nguyên metadata. Adapter không cần thay đổi. Chi tiết, phần tích hợp còn thiếu và cách chạy lại: [đối chiếu FastAPI](DOI-CHIEU-FASTAPI.md).

## Rà chất lượng chunk (bản 1.1.0)

- Chỉ dẫn `content_type`, `retrieval_eligible`, `quality_warnings` và `page_context_source_ids` nằm trong dữ liệu nội bộ; không thêm các trường này vào public `Source` của FastAPI.
- T07 dùng `retrieval_eligible=true` để chọn ứng viên độc lập. Các nhãn hình, ô bảng, quiz/đáp án lựa chọn và công thức dàn dòng vẫn giữ nguyên text/box nhưng chỉ dùng cùng ngữ cảnh trang. Cờ này là quy tắc thận trọng, không phải chứng nhận đúng kiến thức.
- Các vùng hai cột và side note được nhóm riêng; bullet không bị đưa nhầm vào tiêu đề. Không chép thêm chữ trong hình, không đoán đáp án quiz hoặc sửa công thức theo kiến thức ngoài nguồn.
- Bản 1.1.0 tạo source ID mới. Khi nạp lại dữ liệu, dùng một snapshot/phiên bản nhất quán; T06 cần xử lý thay snapshot theo giao dịch thay vì xếp chồng nguồn cũ và mới.
- Kết quả release: 148 đoạn trích, 63 ứng viên truy xuất độc lập và 85 đoạn chỉ làm ngữ cảnh. Đây là kết quả trên hai PDF đã chọn, không bảo đảm đọc đúng mọi bố cục khác.

## Xác minh bản bàn giao

```powershell
python -m unittest discover -s tests/pdf_processing -p "test_*.py" -v
python scripts/verify-pdf-processing.py --manifest ../t03-bao/data/source-manifest.json --results data/processed/t04-release
python scripts/check-fastapi-compatibility.py --backend-root . --results data/processed/t04-release
```

Nhánh GitHub [`feat/t04-pdf-processing`](https://github.com/mkdayyyy/adaptive-reading-assistant/tree/feat/t04-pdf-processing) đã được push, dựa trên FastAPI commit `b1cab16`. Kết quả dữ liệu nằm trong ZIP bàn giao vì `data/processed/` là đầu ra runtime được Git bỏ qua.

Bộ ZIP bàn giao có manifest/PDF tại `data/source-manifest.json` và `data/documents/`. Khi giải nén, dùng đường dẫn manifest này thay cho `../t03-bao/data/source-manifest.json`. Gói là phần bổ sung T04; để kiểm tra backend/API, chép code vào checkout FastAPI hoặc trỏ `--backend-root` tới checkout đầy đủ.
