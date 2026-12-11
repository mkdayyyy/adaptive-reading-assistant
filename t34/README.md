# T34 Cài và chạy lại Trạm đọc

Hướng dẫn này áp dụng cho ZIP T34 gốc hoặc checkout tag `t34-repro-v0.1-rc.1`. Để cài và chạy HexPrism trên nhánh hiện tại, xem [README ở gốc repo](../README.md).

Bộ bàn giao này dành cho Hiếu tự cài trên máy khác. Mã ứng dụng, prompt, model, policy, PDF và index giữ nguyên T30 `aad17152bd9d10924e9fa4fdfee23c7bc5d07870`, tag `t30-research-rc.1`, release ID `84da29fe2f77878ebe46ee52b33458ce477c79ac5416c7c4f551eb2cefb8b983`. T34 bổ sung công cụ đóng gói/cài đặt, lock dependency và hướng dẫn; không thay đổi phiên bản ứng dụng dùng đo.

T30 vẫn là bản ứng viên chờ T24/T28 và phiên đối chiếu nhóm. Gói này phục vụ chạy lại nội bộ; xác nhận Hiếu cài được không tự thay thế nghiệm thu nghiên cứu T30.

## Chuẩn bị

- Python **3.12.10** và Node.js **24.19.0** cùng npm. Phiên bản chính xác này là môi trường đã ghi trong manifest T30.
- Internet để tải Python dependencies và npm packages. ZIP chứa source và index, không kèm Python/Node/node_modules hay môi trường ảo của máy tác giả.
- API key Gemini riêng nếu chạy AI thật. Key chỉ đặt ở `.env` trên máy kiểm tra.

Kiểm tra bằng `python --version`, `node --version`, `npm --version`. Windows có thể dùng `py -3.12` thay `python` nếu có nhiều bản Python; Linux/macOS dùng `python3.12`. Nếu manifest báo sai phiên bản thì cài đúng bản đã khóa, không chạy lại lệnh snapshot để làm mất dấu sai khác.

## Nhận source

Cách 1: tải `deliverables/T34-aad1715-internal.zip` cùng tệp `.sha256`, kiểm tra checksum rồi giải nén vào thư mục mới. Vào thư mục `adaptive-reading-assistant-t34` vừa giải nén.

```powershell
Get-FileHash .\T34-aad1715-internal.zip -Algorithm SHA256
Expand-Archive .\T34-aad1715-internal.zip .\t34-clean
Set-Location .\t34-clean\adaptive-reading-assistant-t34
```

Đối chiếu SHA-256 với tệp đi kèm trước giải nén. Trên Linux/macOS có thể dùng `sha256sum`/`shasum -a 256` và `unzip`.

Cách 2: clone mới repo và checkout tag đóng gói:

```powershell
git clone https://github.com/mkdayyyy/adaptive-reading-assistant.git t34-clean
cd t34-clean
git checkout t34-repro-v0.1-rc.1
```

Không chép `.venv`, `node_modules`, `.env` hoặc DB từ máy đã chạy trước đó. Khi clone, lịch sử evidence cũ trong repo chỉ là tài liệu kiểm chứng; ứng dụng mới tạo dữ liệu chạy thử riêng. ZIP bàn giao đã loại các log và DB phiên cũ.

## Cài đặt

Từ thư mục gốc có `package.json`:

```powershell
python t34/manage.py install
```

Lệnh tạo `.venv`, cài bootstrap theo `t34/bootstrap.lock.txt`, cài toàn bộ dependency theo `t34/requirements.lock.txt`, cài ba package nội bộ bằng đường dẫn tương đối, chạy `pip check`, `npm ci`, nạp index cố định và kiểm tra manifest. Nếu chưa có `.env`, lệnh tạo từ `.env.example`; file `.env` đã có được giữ nguyên.

Cài xong cần thấy thông báo bản cài khớp T30. Có thể kiểm tra lại:

```powershell
python t34/manage.py check
.venv\Scripts\python -m pip check
```

Trên Linux/macOS thay `.venv\Scripts\python` bằng `.venv/bin/python`. Bộ cài dùng đúng lock npm và Python; không chạy `npm update` hoặc `pip install -U` khi đối chiếu phiên bản đã dùng đánh giá.

## Chạy với câu trả lời mô phỏng

```powershell
python t34/manage.py run --mode mock --run-id hieu-mock-01 --port 3034
```

Mở http://127.0.0.1:3034. Nhãn giao diện ghi chế độ mô phỏng; mode này không gọi LLM. Có PDF mẫu HCI hai trang không quiz, The Human tám câu quiz và Elementary Sorts bốn câu. Thử đọc PDF, hỏi theo đoạn được tô màu, mở nguồn, quiz và lưu phiên ở mode này trước khi cấu hình AI.

## Cấu hình và chạy AI thật

Mở `.env` bằng trình soạn thảo trên máy kiểm tra, thay `GEMINI_API_KEY=YOUR_KEY_HERE` bằng key riêng. Không đặt key thật vào `.env.example`, checklist, ảnh hoặc tin nhắn nhóm.

```powershell
python t34/manage.py run --mode rag --run-id hieu-rag-01 --port 3034
```

Dừng server mock trước khi dùng lại cổng. Giao diện phải hiện RAG sẵn sàng. Launcher dùng model `gemini-3.5-flash-lite` và prompt M1/M2/M3 đã khóa; không tự chuyển sang mock nếu thiếu key/lỗi Gemini. Hỏi mới và upload PDF dùng quota API. Lỗi 429 là quota; 503 có thể do provider quá tải. Giữ log lỗi, chờ rồi thử lại có chủ đích; không tự đổi model trong phiên đối chiếu.

## Nạp index hoặc dựng lại

`manage.py install` đã nạp 17 file runtime từ `vendor/t30-runtime.zip`, kiểm tra SHA-256 từng file. Không gọi embeddings khi nạp gói này. Có thể nạp lại nếu chưa cài:

```powershell
.venv\Scripts\python scripts/install-research-runtime.py
```

Nếu báo runtime khác bytes, dùng checkout/giải nén mới. Index này khớp dữ liệu và release đã khóa. Để thử tài liệu riêng, có thể upload trong mode RAG; dữ liệu mới chỉ nằm trong run hiện tại.

`scripts/prepare-pilot.py --build` vẫn có trong source để dựng index khi phát triển. Dựng lại sẽ gọi Gemini embeddings và tạo snapshot runtime khác; dùng một bản sao phát triển riêng và ghi phiên bản mới, không coi đó là index T30 nguyên bản.

## Baseline và thích ứng

Ở mục Chế độ trên giao diện, chọn **Baseline M1**: ô mức bị khóa và câu hỏi luôn dùng M1. Chọn **Thích ứng**: có M1/M2/M3, feedback/quiz tạo đề nghị; mức giữ nguyên tới khi đồng ý. Từ chối giữ mức; Giữ mức ngăn đề nghị mới. Nhãn mức của câu trả lời cũ vẫn phản ánh mức lúc sinh câu đó.

Để kiểm tra lần lượt: hỏi → bấm citation và kiểm tra đúng trang/highlight → làm quiz → đọc lý do đề nghị → đồng ý → hỏi lại; tiếp tục thử từ chối và giữ mức. Tải lại trang để kiểm tra tài liệu, trang, lịch sử, quiz, mức và chế độ được khôi phục.

Chờ feedback/quiz lưu xong và nút gửi được bật lại trước khi đổi giữ mức. Bản T30 có thể trả `REVISION_CONFLICT` nếu thao tác thay đổi phiên chồng nhau; xem trạng thái mới nhất rồi thao tác lại. Ghi nhận và phạm vi xử lý nằm ở [lỗi đã quan sát](KNOWN-ISSUES.md).

## Reset phiên chạy thử

Cách nhanh để có phiên hoàn toàn mới: dừng server, chọn `--run-id` mới rồi mở lại trang. Nếu muốn reset một run cũ:

```powershell
# Dừng server của hieu-mock-01 bằng Ctrl+C trước.
python t34/manage.py reset --run-id hieu-mock-01
python t34/manage.py run --mode mock --run-id hieu-mock-01 --port 3034
```

Lệnh reset chuyển đúng thư mục rehearsal đó vào `data/rehearsal/archive/`, giữ bản cũ để đối chiếu. Nó không đụng `data/research/`. Tải lại trình duyệt để bỏ tham chiếu phiên cũ và tạo phiên mới. Mã người tham gia trên trình duyệt có thể giữ nguyên; session ID và lịch sử trong DB mới phải khác. Muốn thử người khác trên cùng run, nhập mã kiểm thử giả ở ô Mã người tham gia, không dùng mã SV hay ngày sinh.

## Hiếu ghi kết quả

Làm theo [checklist](CHECKLIST.md), ghi hệ điều hành, Python/Node, commit ứng dụng, SHA-256 ZIP, ngày chạy, từng bước đạt/chưa đạt và lỗi. Sao chép `t34/confirmation.template.json` thành `t34/confirmation.json`, điền sau khi thực hiện. Xác nhận phải là chạy trên máy khác, không lấy kết quả tự động của máy tác giả thay cho bước này.

Khi lỗi, gửi bước cuối, thông báo lỗi, mode mock/RAG, run ID giả và log kỹ thuật đã kiểm tra nội dung. Không gửi key hoặc dữ liệu người tham gia nghiên cứu. Nhóm sửa thì giữ tag cũ, tạo tag mới và ghi thay đổi; không tự ghép bản sửa vào phiên đã đo.

## Kiểm thử tự động tùy chọn

```powershell
npm run check
npx playwright test
python -m unittest discover -s t34/tests -p "test_*.py"
```

Hai lệnh đầu kiểm tra app T30; lệnh cuối kiểm tra bộ đóng gói/reset T34. Playwright thường dùng mock. Muốn chạy kịch bản Gemini thật, cấu hình key local rồi dùng `npx playwright test -c playwright.live.config.mjs`; lệnh này có gọi AI thật và tiêu thụ quota.

## Phạm vi tài liệu

PDF `data/hci-reading-sample.pdf` là tự soạn, CC0-1.0. Hai PDF học phần và index tương ứng chỉ nằm trong gói nội bộ nhóm; metadata hiện ghi chưa xác định giấy phép, chỉ dùng học tập nội bộ. Không coi toàn bộ gói là CC0 hoặc phát hành lại các slide ra ngoài phạm vi này. Chi tiết nguồn và tài nguyên thiếu nằm ở [bảng tài nguyên](RESOURCE-INVENTORY.md).
