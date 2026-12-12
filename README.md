# HexPrism

Trợ lý đọc hiểu PDF của Nhóm 4. Bạn có thể hỏi theo đoạn nguồn, mở trích dẫn trong PDF và làm quiz theo tài liệu đang đọc.

Thư viện nhận tối đa 5 PDF, 100 trang cộng dồn và 5 MB mỗi tệp. Câu hỏi nối tiếp trong chế độ RAG dùng lượt trước cùng phiên và phạm vi nguồn. Nếu chưa rõ câu hỏi, HexPrism sẽ hỏi lại ở khung trả lời.

## Cài đặt và chạy thử

Cần **Python 3.10 trở lên**, **Node.js 24.x** có npm và kết nối Internet để cài thư viện lần đầu. Dùng cùng một lệnh Python cho cả bước cài và chạy (`python` trong các ví dụ dưới đây).

Nếu nhận ZIP, hãy giải nén rồi mở PowerShell trong thư mục `adaptive-reading-assistant-t34`. Nếu dùng Git, lấy nhánh `main` và mở terminal ở thư mục repo. Trong cả hai trường hợp, thư mục gốc là nơi có `package.json` và `.env.example`.

```powershell
python --version
node --version
python t34/manage.py install
python t34/manage.py run --mode mock --run-id hexprism-mock-01 --port 3034
```

Mở <http://127.0.0.1:3034>. Chế độ mock dùng câu trả lời mẫu và không cần API key. Bạn có thể mở PDF, chọn đoạn nguồn, bấm trích dẫn trong câu trả lời rồi tải lại trang để kiểm tra phiên đã lưu.

## Chạy với Gemini

1. Mở tệp `.env` **cùng thư mục với `package.json`**. Lệnh `install` tự tạo `.env` từ `.env.example` nếu chưa có. Nếu cần tạo thủ công trên Windows, chạy `Copy-Item .env.example .env` trong thư mục gốc khi chưa có `.env`.
2. Trong `.env`, thay `YOUR_KEY_HERE` ở dòng `GEMINI_API_KEY=YOUR_KEY_HERE` bằng API key Gemini của bạn rồi lưu. Chỉ đặt key thật trong `.env`.
3. Nếu đang chạy mock ở cổng 3034, bấm `Ctrl+C` trong cửa sổ chạy server. Sau đó khởi động chế độ RAG bằng lệnh sau và mở lại <http://127.0.0.1:3034>.

```powershell
python t34/manage.py run --mode rag --run-id hexprism-rag-01 --port 3034
```

Lệnh `--mode rag` chọn chế độ chạy. Bạn chỉ cần sửa dòng key trong `.env`. Chế độ này gọi Gemini để trả lời theo PDF và lập chỉ mục khi thêm PDF. Mỗi run ID lưu một bộ dữ liệu dưới `data/rehearsal/<run-id>/`. Dùng lại cùng run ID để tiếp tục phiên tương ứng hoặc đặt ID mới khi đổi chế độ hay muốn thử từ đầu.

## Kiểm thử và đóng gói

```powershell
python t34/manage.py check
npm run check
npx playwright test
.\.venv\Scripts\python.exe -m unittest discover -s t34/tests -p "test_*.py"
```

Bộ test trình duyệt mặc định dùng mock. Nếu Playwright báo thiếu Chromium, chạy `npx playwright install chromium` rồi thử lại. Lệnh `npx playwright test -c playwright.live.config.mjs` cần key Gemini và sử dụng quota API.

Để tạo ZIP bàn giao nội bộ và kiểm tra gói, chạy các lệnh sau.

```powershell
python t34/package.py
python t34/check_package.py output/HexPrism-internal.zip
```

Công cụ T27 đánh giá câu trả lời M1/M2/M3 theo bộ câu hỏi dev T02. Đường dẫn đến bộ dữ liệu và log T17 dùng cho replay được truyền riêng khi chạy. Xem [hướng dẫn T27](docs/T27-ai-dev.md).

## Bản nghiên cứu

Bản T30 và bộ bàn giao T34 gốc có hướng dẫn riêng tại [T30](docs/T30.md) và [T34](t34/README.md). Dùng tag `t34-repro-v0.1-rc.1` hoặc ZIP `deliverables/T34-aad1715-internal.zip` để cài lại bản từng dùng đối chiếu.

`scripts/research-release.py check` kiểm tra đúng phiên bản môi trường đã khóa. Lệnh `check --ready` và launcher nghiên cứu còn kiểm tra đầu vào T24/T28, xác nhận của nhóm và báo cáo thuộc đúng bản phát hành.
