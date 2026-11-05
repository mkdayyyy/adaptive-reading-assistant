# T09 — Truy xuất ngữ nghĩa HCI/DSA

Package Python độc lập, phiên bản 0.2.0, dùng embedding API và cosine similarity cục bộ. Bản T09.b có 2 PDF/56 trang, 148 chunk gốc T04 1.1.0 và 63 vector thật: 41 HCI, 22 DSA. Snapshot/ID/trang/tọa độ T04 được giữ nguyên; 85 đoạn chỉ dùng cùng ngữ cảnh không được tự xếp hạng.

**Kết quả dev:** Hit@5 **13/16 (81,25%)**, chưa đạt mục tiêu nội bộ 14/16. HCI 10/13, DSA 3/3. Có 12/16 câu lấy đủ mọi quote chuẩn. Xem [báo cáo T09.b](BAO-CAO-T09B.md), [kết quả từng câu](reports/retrieval-dev.json) và [các lỗi còn lại](reports/failure-cases-t09b.json).

## Lấy dữ liệu bàn giao

Code, tests, cấu hình tham chiếu và kết quả đo nằm trên Git. **T09b-RAG-HCI-DSA.zip** đính kèm task chứa PDF, index/vector và các request/response kỹ thuật. ZIP không chứa API key hoặc tập holdout.

Gói bàn giao chỉ giữ dữ liệu, index và bằng chứng cần để chạy/xác minh; không đóng kèm code, scripts, tests hoặc dependency files. Lấy các phần đó từ GitHub. Tên thư mục bàn giao và báo cáo không ghi ngày; timestamp kỹ thuật trong JSON được giữ để đối chiếu.

Sau khi clone nhánh T09.b, giải nén ZIP rồi chép ba thư mục `T09b/data/`, `T09b/index/`, `T09b/evaluation/` vào `retrieval/`. Giữ source của checkout hiện tại. Khi đó có:

```text
retrieval/
  data/hci-the-human/             PDF + chunks + metadata
  data/dsa-elementary-sorts/      PDF + chunks + metadata
  index/hci-dsa-v1/
    collection.json              Collection có 2 index con
    hci-the-human/               Index HCI tái sử dụng từ T09.a
    dsa-elementary-sorts/        Index DSA mới
  evaluation/t09b-dev-v1/        Plan, 16 kết quả và raw embedding câu hỏi
```

Thư mục `config/` trên Git là bản cấu hình tham chiếu. Khi chạy, module dùng cấu hình và vector thật dưới `index/`. `.env`, PDF/index, cache và runtime được Git bỏ qua.

## Chạy nhanh

Yêu cầu Python 3.10 trở lên; retrieval chỉ dùng thư viện chuẩn. Chạy từ `retrieval/`. Tạo `.env` từ `.env.example` và điền key, hoặc đặt biến môi trường `GEMINI_API_KEY`.

```powershell
python -m rag_retrieval query --index index/hci-dsa-v1 --document-id dsa-elementary-sorts --question "Selection sort tìm và đổi chỗ phần tử nào ở mỗi vòng?" --env-file .env --audit-dir runtime/query-01 --out runtime/query-01-response.json
```

Truy vấn mới gọi embedding API rồi tính cosine tại máy. Không cần dựng lại index. `--out` phải là file mới. Đúng request đã có trong `--audit-dir` được phát lại từ cache; câu hỏi khác vẫn cần API key. Bỏ `--document-id` để tìm trên cả bộ HCI/DSA; trong luồng đọc PDF nên truyền document ID hiện tại.

## Callable cho T13/T16

Cài từ gốc repository bằng `python -m pip install -e ./retrieval`, sau đó:

```python
from rag_retrieval import open_retriever, load_env

load_env(".env")  # Có thể bỏ nếu đã đặt biến môi trường.
retriever = open_retriever("retrieval/index/hci-dsa-v1")

def retrieve(question, document_id=None, top_k=5):
    return retriever.retrieve(question, document_id=document_id, top_k=top_k)

context = retrieve("Insertion sort đưa phần tử về đúng chỗ thế nào?",
                   document_id="dsa-elementary-sorts")
```

Khởi tạo một lần khi ứng dụng chạy. Hàm đồng bộ; backend bất đồng bộ nên gọi trong worker/thread pool. `Retriever` và index đơn T09.a vẫn tương thích; `open_retriever` tự chọn loader index đơn hoặc collection. Một truy vấn chỉ cần một vector câu hỏi dù tìm qua hai index con.

Mỗi hit có `rank`, `score`, `text`, `section`, `source_id`, `document_id`, `file_name`, `pdf_url`, `page_number`, `original_page_number`, `bbox`, `bounding_boxes`, `coordinate_system`, chỉ dẫn chất lượng và `context_sources`. Score là cosine, không phải xác suất đủ căn cứ.

Các đoạn ngữ cảnh giữ ID riêng, không tính thêm vào top k và không trở thành bằng chứng độc lập. Module đi ngược quan hệ `page_context_source_ids` của T04, chỉ ghép đoạn phụ cùng trang/cùng section với hit. Hiện chưa mở rộng sang chunk độc lập liền kề, vì vậy DEV-06 thiếu một phần danh sách trí nhớ dù Hit@5 đạt.

Để tạo public `Source` theo contract, đổi `source_id` thành `id`, chỉ lấy `id`, `document_id`, `page_number`, `bbox`, `coordinate_system`, `text`, `section`. Không gán text ngữ cảnh vào ID của hit. Backend cần nạp metadata và phục vụ hai PDF tại `/files/hci-the-human.pdf`, `/files/dsa-elementary-sorts.pdf`. DSA trang vật lý 1–16 ứng với trang gốc 19–34. Tọa độ là PDF points, gốc trên trái của trang chưa xoay; viewer xử lý zoom/xoay.

Module chưa tự nối endpoint hoặc sinh đáp án. T13 cần kiểm tra đủ căn cứ và citation; luôn có top 5 không chứng minh nguồn chứa câu trả lời.

## Cấu hình cố định của phép đo

- Model `gemini-embedding-2`, 3072 chiều; một text/request `embedContent`.
- Tài liệu: `title: {document title / section} | text: {chunk text}`.
- Câu hỏi: `task: question answering | query: {question}`.
- Chỉ xếp hạng chunk `retrieval_eligible=true`; vector được chuẩn hóa L2 khi load/query, cosine giảm dần, phân xử bằng source ID khi bằng điểm.
- Không có reranker, ngưỡng loại bỏ hoặc sửa eligibility để đạt điểm. HCI giữ nguyên vector của T09.a; DSA bổ sung 22 vector.
- Cấu hình/index có checksum; collection chỉ tham chiếu index con trong cùng cây thư mục, từ chối path thoát ra ngoài hoặc dữ liệu sai hash.
- Giãn tối thiểu 5 giây giữa thời điểm bắt đầu request trong một client; tối đa một retry cho lỗi tạm thời. Không retry nếu provider yêu cầu chờ quá 60 giây. Chưa điều phối quota giữa nhiều tiến trình.

Định dạng input theo [hướng dẫn embedding](https://ai.google.dev/gemini-api/docs/embeddings); REST theo [API reference](https://ai.google.dev/api/embeddings). Các record lưu model yêu cầu; nếu API không trả model version thì giữ `model_returned: null`. Header/key không được ghi vào record.

## Đo dev và xác minh

16 câu đủ căn cứ của dev T02 v0.2.0 được chốt trong plan trước khi gửi câu hỏi đi. Đáp án/quote chuẩn chỉ dùng để chấm tại máy. Bốn câu thiếu căn cứ không thuộc mẫu số 16. Holdout không được đọc hoặc gửi đến API.

Hit@5 đạt khi có ít nhất một chunk độc lập trong top 5 chứa một phần hoặc toàn bộ quote chuẩn đúng document/page. Quote được ánh xạ bằng chuỗi word tokens liên tiếp sau NFKC/casefold; không coi “đúng trang” là đủ. Một quote có thể trải qua nhiều chunk. **Độ bao phủ đầy đủ** chỉ đạt khi top 5 cộng ngữ cảnh chứa đủ mọi span quote; kết quả này được báo riêng để không đồng nhất hit với đủ căn cứ.

Phạm vi chính: tài liệu được chọn. Phạm vi phụ: cả collection. Cả hai đạt 13/16 Hit@5, 12/16 đủ quote. Đây là kết quả trên dev; chưa đo khả năng khái quát trên holdout.

```powershell
python -m unittest discover -s tests -v
python scripts/verify_t09b.py
```

Có 27 kiểm tra offline với vector tổng hợp, không tính là phép đo truy xuất thật. Lệnh xác minh đối chiếu 63 vector với raw response, PDF/snapshot/checksum, ánh xạ quote và phát lại 16 câu trong cả hai phạm vi, không có API key và không gọi mạng.

Để chạy một đợt dev mới từ cùng bộ T02 (đường dẫn có thể thay theo nơi lưu dữ liệu):

```powershell
python scripts/evaluate_dev.py prepare --collection index/hci-dsa-v1 --out evaluation/dev-new --dev-file ../../t03-bao/data/dev.json --bundle data/hci-the-human --bundle data/dsa-elementary-sorts
python scripts/evaluate_dev.py run --collection index/hci-dsa-v1 --out evaluation/dev-new --env-file .env
```

Lệnh prepare tạo plan/gold mapping trước khi chạy. Lệnh run có thể tiếp tục đợt dở bằng cache và các case đã lưu; không thay đổi plan/index giữa chừng. Chỉ chạy một tiến trình trên mỗi output directory. Mọi thay đổi chính sách tiếp theo cần đợt/config mới, giữ kết quả baseline này.

## Dựng index mới

Đặt các bundle T04 đã xác minh dưới `data/`, chọn output mới:

```powershell
python -m rag_retrieval build --bundle data/hci-the-human --out index/hci-dsa-v2/hci-the-human --env-file .env
python -m rag_retrieval build --bundle data/dsa-elementary-sorts --out index/hci-dsa-v2/dsa-elementary-sorts --env-file .env
python -m rag_retrieval collection --out index/hci-dsa-v2 --index index/hci-dsa-v2/hci-the-human --index index/hci-dsa-v2/dsa-elementary-sorts
```

Index chỉ sẵn sàng sau khi đủ vector. Nếu builder dở, cùng lệnh/cùng đầu vào sẽ dùng request thành công đã cache. Không chạy hai builder cùng thư mục. `scripts/prepare_document.py` sao chép/kiểm tra bundle cho một PDF; script `prepare_hci.py` cũ vẫn phục vụ T09.a.

T09.a và gói ZIP cũ được giữ nguyên để đối chiếu. T09.b hoàn thành code/index/phép đo và ghi lỗi còn lại; mục tiêu nội bộ 14/16 chưa đạt. Các hướng cải thiện đề xuất chưa được triển khai: rà exclusion của văn bản dạng danh sách, mở rộng ngữ cảnh liền kề có giới hạn và cải thiện thứ hạng trên dev.
