# T09.a — Chỉ mục và truy xuất HCI

Module Python độc lập cho truy xuất ngữ nghĩa trên PDF **The Human**. Đầu vào là snapshot T04 1.1.0: 71 chunk, gồm 41 ứng viên độc lập và 30 đoạn chỉ làm ngữ cảnh. PDF, text, ID nguồn và tọa độ được giữ nguyên.

## Source GitHub và dữ liệu bàn giao

Thư mục `retrieval/` là package độc lập trên nền nhánh T04. Code, tests, cấu hình tham chiếu và báo cáo kiểm tra được lưu trên Git; dữ liệu runtime nằm trong **T09a-RAG-HCI.zip** đính kèm task T09.a.

Sau khi clone repository, giải nén ZIP rồi chép ba thư mục `T09a/data/`, `T09a/index/`, `T09a/evaluation/` vào `retrieval/`. Khi đó có `retrieval/data/hci-the-human/`, `retrieval/index/hci-v1/`, `retrieval/evaluation/smoke-dev01/`. Giữ source code của checkout hiện tại. Sau đó `cd retrieval` và chạy các lệnh bên dưới.

`config/hci-v1.json` là bản cấu hình tham chiếu của index đã bàn giao; khi chạy, Retriever đọc `index/hci-v1/config.json` cùng vector/metadata trong ZIP. `reports/` lưu kết quả smoke, xác minh và 15 kiểm tra offline để review trực tiếp trên GitHub. `.env`, PDF, vector, cache, raw API responses và đầu ra runtime được Git bỏ qua.

Để backend ở thư mục gốc import được module, chạy `python -m pip install -e ./retrieval` từ gốc repository. Các thay đổi này chưa tự nối retrieval vào endpoint hỏi đáp.

## Chạy nhanh

Yêu cầu Python 3.10 trở lên; phần retrieval chỉ dùng thư viện chuẩn, không cần cài thư viện ngoài. Chạy các lệnh sau từ thư mục chứa README này.

1. Tạo `.env` từ `.env.example`, điền `GEMINI_API_KEY`; hoặc đặt biến môi trường cùng tên. File khóa không thuộc gói bàn giao.
2. Gọi chỉ mục đã dựng:

```powershell
python -m rag_retrieval query --index index/hci-v1 --document-id hci-the-human --question "Tri giác thị giác gồm hai giai đoạn nào?" --env-file .env --audit-dir runtime/query-01 --out runtime/query-01-response.json
```

Mỗi câu hỏi mới gọi embedding API; phép tính cosine chạy cục bộ. Không cần dựng lại index cho mỗi câu hỏi. `--out` phải là file mới. Nếu tái sử dụng cùng `--audit-dir`, đúng request đã lưu được đọc từ cache; câu hỏi khác vẫn cần API key.

## Callable bàn giao cho T13.a

```python
from rag_retrieval import Retriever, load_env

load_env(".env")  # Bỏ dòng này nếu đã đặt biến môi trường.
retriever = Retriever("index/hci-v1")  # Khởi tạo một lần khi ứng dụng chạy.

def retrieve(question, document_id="hci-the-human", top_k=5):
    return retriever.retrieve(question, document_id=document_id, top_k=top_k)

context = retrieve("Theo slide, tri giác thị giác gồm hai giai đoạn nào?")
```

Nếu tích hợp từ repository khác, chép thư mục `rag_retrieval/` và bộ dữ liệu/index vào dự án, hoặc cài package bằng `python -m pip install /duong/dan/toi/t09-rag`. Đặt đường dẫn index theo cấu hình ứng dụng, không cố định đường dẫn máy cá nhân. Callable là đồng bộ; backend bất đồng bộ nên gọi trong worker/thread pool.

Mỗi kết quả có:

| Trường | Ý nghĩa |
| --- | --- |
| `rank`, `score` | Thứ hạng và cosine similarity; score không phải xác suất đủ căn cứ |
| `text`, `section` | Nguyên văn chunk và tiêu đề vùng |
| `source_id`, `document_id` | ID từ snapshot T04, dùng nhất quán trong citation |
| `file_name`, `pdf_url` | File gốc và hợp đồng URL phục vụ PDF |
| `page_number`, `original_page_number` | Trang vật lý từ 1 và trang gốc |
| `bbox`, `bounding_boxes`, `coordinate_system` | Tọa độ PDF points, gốc trên trái, trang chưa xoay |
| `retrieval_eligible`, `quality_warnings` | Chỉ dẫn chất lượng từ T04 |
| `context_sources` | Đoạn ngữ cảnh phụ có ID riêng; không tính thêm vào top k |

T04 dùng `page_context_source_ids` ở các đoạn phụ để trỏ về ứng viên độc lập. Retriever đi theo quan hệ ngược này, chỉ ghép ngữ cảnh cùng trang và cùng section. Các đoạn phụ không được tự xếp hạng hoặc trở thành bằng chứng độc lập.

Khi trả `Source` theo API contract, đổi `source_id` thành `id` và chỉ lấy các trường public: `id`, `document_id`, `page_number`, `bbox`, `coordinate_system`, `text`, `section`. Các trường chấm điểm/chất lượng là dữ liệu nội bộ. Đối với ngữ cảnh phụ, dùng chính ID của đoạn phụ; không gán text của đoạn phụ vào ID của hit.

T13 dùng danh sách trên làm context và kiểm tra citation trước khi trả đáp án. Module này chưa sinh đáp án hoặc xác nhận câu hỏi đủ căn cứ. Luôn có top k gần nhất không có nghĩa tài liệu chứa câu trả lời.

## Chỉ mục và cấu hình

- Model cố định của release: `gemini-embedding-2`, vector 3072 chiều, một request `embedContent` cho một text.
- Dữ liệu embedding: `title: {document title / section} | text: {chunk text}`.
- Câu hỏi embedding: `task: question answering | query: {question}`.
- Tính cosine bằng tích vô hướng của vector đã chuẩn hóa L2. Xếp theo điểm giảm dần, dùng source ID để phân xử khi bằng điểm; không có ngưỡng loại bỏ hoặc reranker.
- `index/hci-v1/config.json` ghi hash đầu vào, số vector, template, chính sách ứng viên/ngữ cảnh và hash file index.
- `index/hci-v1/requests/` lưu request/response kỹ thuật, không lưu khóa hoặc header xác thực. API response không trả model version thì ghi `model_returned: null`, không suy ra version.
- Mặc định giãn ít nhất 5 giây giữa thời điểm bắt đầu các request trong một client; tối đa một lượt retry cho lỗi tạm thời. Không retry nếu nhà cung cấp yêu cầu chờ quá 60 giây. Đây không phải bộ điều phối quota giữa nhiều tiến trình.

Định dạng embedding theo [hướng dẫn embedding](https://ai.google.dev/gemini-api/docs/embeddings); phương thức REST theo [API reference](https://ai.google.dev/api/embeddings).

## Xác minh offline

```powershell
python -m unittest discover -s tests -v
python scripts/verify_release.py
```

Lệnh xác minh đối chiếu PDF/hash, metadata, vector với raw response và phát lại đúng câu hỏi smoke từ cache mà không có API key, không gọi mạng. Đây là phát lại kết quả đã có, không phải một lượt truy xuất trực tuyến mới. Các unit test dùng vector tổng hợp để kiểm tra logic, không tính vào kết quả truy xuất thật.

Kết quả trực tuyến của câu DEV-01 được lưu tại `evaluation/smoke-dev01/response.json`; phiếu đối chiếu quote tại `evaluation/smoke-dev01/review.json`. ID chuẩn cũ theo trang được ánh xạ bằng document, page và quote, không so trực tiếp với ID chunk mới.

## Dựng lại từ dữ liệu bàn giao

```powershell
python -m rag_retrieval build --bundle data/hci-the-human --out index/hci-v2 --env-file .env
```

Chọn thư mục mới khi chỉ mục đã sẵn sàng. Nếu một đợt bị lỗi giữa chừng, chạy lại cùng lệnh để dùng các request thành công đã cache; đầu vào và cấu hình phải khớp build plan. Không chạy hai builder đồng thời trên cùng thư mục. `config.json` chỉ được xuất sau khi đủ vector; Retriever từ chối index thiếu, sai hash hoặc cấu hình không tương thích.

Để đóng băng lại đầu vào từ T04:

```powershell
python scripts/prepare_hci.py --release-document ../../adaptive-reading-assistant-t04/data/processed/t04-release/hci-the-human --pdf ../../t03-bao/data/documents/the-human.pdf --out data/hci-new-snapshot
```

Để chạy smoke trực tuyến mới với bộ dev T02:

```powershell
python scripts/smoke_dev.py --dev-file ../../t03-bao/data/dev.json --case-id DEV-01 --index index/hci-v1 --out evaluation/smoke-new --env-file .env
```

## Phạm vi và phần tích hợp tiếp

Bản này phục vụ một tài liệu `hci-the-human`. Document ID khác bị từ chối trước khi gọi API. `pdf_url` là hợp đồng; module không tự đăng ký file vào FastAPI hoặc phục vụ HTTP. Bên tích hợp cần phục vụ `data/hci-the-human/the-human.pdf` tại `/files/hci-the-human.pdf`, đồng thời nạp snapshot `source-metadata.json` tương ứng.

T09.b mở rộng HCI/DSA và đo 16 câu dev đủ căn cứ. Kết quả một câu smoke của T09.a không thay phép đo đó. Holdout không được đưa vào luồng build, smoke hoặc bàn giao này. Code/dữ liệu nguồn T02 và T04 được giữ nguyên.
