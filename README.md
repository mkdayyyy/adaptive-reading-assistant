# HexPrism

Trợ lý đọc hiểu PDF của Nhóm 4. Bạn có thể hỏi theo đoạn nguồn, mở trích dẫn trong PDF và làm quiz theo tài liệu đang đọc.

Thư viện nhận tối đa 5 PDF, 100 trang cộng dồn và 5 MB mỗi tệp. Câu hỏi nối tiếp trong chế độ RAG dùng lượt trước cùng phiên và phạm vi nguồn. Nếu chưa rõ câu hỏi, HexPrism sẽ hỏi lại ở khung trả lời.

## Cài và chạy

Cần Python **3.10 trở lên** và Node.js **24.x** có npm. Dùng cùng một lệnh Python cho cả bước cài và chạy.

```powershell
python t34/manage.py install
python t34/manage.py run --mode mock --run-id hexprism-mock-01 --port 3034
```

Mở <http://127.0.0.1:3034>. Chế độ mock dùng câu trả lời mẫu. Muốn dùng Gemini, điền key riêng trong `.env` được tạo khi cài rồi chạy:

```powershell
python t34/manage.py run --mode rag --run-id hexprism-rag-01 --port 3034
```

Bộ cài tạo môi trường Python, cài dependency từ `requirements-dev.txt`, chạy `npm ci` và nạp 17 tệp dữ liệu/index từ gói runtime T30. Lệnh `python t34/manage.py check` kiểm tra các tệp của bản phát hành. Mỗi lượt chạy thử lưu dữ liệu riêng dưới `data/rehearsal/<run-id>/` và ghi mã bản phát hành theo môi trường thực tế. Khi đổi mode hoặc môi trường, dùng run ID mới.

## Kiểm thử và đóng gói

```powershell
npm run check
npx playwright test
.venv\Scripts\python -m unittest discover -s t34/tests -p "test_*.py"
python t34/package.py
python t34/check_package.py output/HexPrism-internal.zip
```

ZIP chỉ dùng nội bộ nhóm. Bộ test trình duyệt mặc định chạy mock. Lệnh `npx playwright test -c playwright.live.config.mjs` gọi Gemini thật và sử dụng quota API.

Công cụ T27 đánh giá câu trả lời M1/M2/M3 theo bộ câu hỏi dev T02. Đường dẫn đến bộ dữ liệu và log T17 dùng cho replay được truyền riêng khi chạy. Xem [hướng dẫn T27](docs/T27-ai-dev.md).

## Bản nghiên cứu

Bản T30 và bộ bàn giao T34 gốc có hướng dẫn riêng tại [T30](docs/T30.md) và [T34](t34/README.md). Dùng tag `t34-repro-v0.1-rc.1` hoặc ZIP `deliverables/T34-aad1715-internal.zip` để cài lại bản từng dùng đối chiếu.

`scripts/research-release.py check` kiểm tra đúng phiên bản môi trường đã khóa. Lệnh `check --ready` và launcher nghiên cứu còn kiểm tra đầu vào T24/T28, xác nhận của nhóm và báo cáo thuộc đúng bản phát hành.
