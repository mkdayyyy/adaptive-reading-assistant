# Bộ chạy đánh giá AI trên dev

Runner chạy câu hỏi dev T02 ở M1, M2 và M3 qua `POST /api/v1/questions` của FastAPI. Mỗi lượt lưu câu hỏi, mức gửi và mức trả về, câu trả lời, dẫn nguồn, độ trễ, lỗi và thông tin phiên bản để chấm theo rubric T21 đi kèm gói bàn giao.

## Chạy thử

Chạy từ gốc repo. Nếu cần dựng lại môi trường, chạy `python -m venv .venv` rồi `./.venv/Scripts/python.exe -m pip install -r requirements-dev.txt`. Đặt index và dữ liệu từ gói T09.b vào `retrieval/index/hci-dsa-v1` và `retrieval/data`.

Dùng `--dev-file` để trỏ tới file dev trong gói T02. Với replay, dùng `--replay-dir` để trỏ tới thư mục bàn giao T17 có `live-dev-v2` và `live-dev-v2-retry`. Các đường dẫn mẫu dưới đây theo cấu trúc workspace của nhóm.

```powershell
$python = './.venv/Scripts/python.exe'
$runner = './scripts/evaluate-ai-dev.py'
& $python -X utf8 $runner run --mode replay --dev-file '../t03-bao/data/dev.json' --replay-dir '../output/ban-giao-t17' --out './output/replay-moi'
```

Mặc định chạy `DEV-01`, `DEV-14` và `DEV-18` ở cả ba mức. Chọn ca và mức bằng `--case DEV-01 --level M1`. Lặp lại mỗi tùy chọn để chọn thêm. Replay dùng embedding, thứ tự đoạn nguồn và phản hồi Gemini đã lưu ở T17. Công cụ đối chiếu nội dung yêu cầu và kiểm tra API hiện tại xử lý được các phản hồi cũ. Prompt và schema mà Gemini từng chạy thuộc bản T17. Sáu câu có log gồm DEV-01, DEV-08, DEV-14, DEV-16, DEV-18 và DEV-20. Dùng chế độ live để đánh giá thứ hạng truy xuất, prompt và phân biệt trạng thái hiện tại. Chọn một thư mục output mới cho mỗi lần chạy.

### Chạy live

Trên môi trường kết nối được Gemini, cấu hình `GEMINI_API_KEY` bằng biến môi trường hoặc file cục bộ truyền qua `--env-file`. Chế độ live gọi dịch vụ embedding và Gemini với câu hỏi dev và các đoạn trích liên quan.

```powershell
& $python -X utf8 $runner run --mode live --dev-file '../t03-bao/data/dev.json' --out './output/live-moi'
```

Thêm `--config` để dùng một cấu hình generation cụ thể. `--dev-file` chọn file đầu vào có nhãn T02 và split dev. Khi lỗi truy xuất, giới hạn quota hoặc lỗi provider liên tiếp làm dừng đợt live, `summary.json` ghi cả lỗi dừng và các ca chưa thử. Tiến trình trả mã khác 0 khi đợt chạy có lỗi hoặc thiếu ca.

## Chấm và tổng hợp

| Tệp | Nội dung |
| --- | --- |
| `results.jsonl` | Mỗi lượt một dòng, giữ nguyên văn câu trả lời và citations. `versions` ghi commit và SHA-256 của runner, script gọi API, bộ dev, config, schema và index. `generation_attempts` ghi mã HTTP, lỗi, validation và phiên bản model trả về nếu có. |
| `grading.csv` | Bảng UTF-8 để chấm. Có trạng thái, các trang dẫn, lỗi, sự cố nội bộ, số lần gọi sinh và đường dẫn tới bằng chứng. |
| `references.json` | Điểm bắt buộc, đáp án, nguồn tham chiếu và kết luận bị cấm cho các câu đã chọn. Chỉ dùng khi chấm. |
| `summary.json` | Số lượt dự kiến, đã thử và chưa thử, phân bố trạng thái, tỷ lệ lỗi kỹ thuật, số ca có retry hoặc sửa output, độ trễ trung vị và lớn nhất. Có tổng chung và theo mức. |
| `capture/` | Request và response API gốc theo ca, context truy xuất, log từng lần gọi và validation để kiểm tra bằng chứng. |

Điền `answer_correctness`, `citation_correctness` và `groundedness` bằng `0`, `1`, `2`, `N/A` hoặc `KĐG` theo rubric. Giữ ô trống khi đang chờ chấm, giữ `case_id` và `level`, và ghi lý do vào `notes`. Lượt lỗi kỹ thuật được điền sẵn `KĐG`. Khi một ca phục hồi sau lỗi tạm thời, sự cố vẫn xuất hiện trong `incidents`.

```powershell
& $python -X utf8 $runner summarize --run './output/replay-moi'
```

Lệnh ghi `summary-graded.json` theo công thức T21 là `100 × tổng điểm / (2 × số lượt có điểm)`, kèm tử số, mẫu số, số lượt `N/A`, `KĐG` và chưa chấm. Dùng `--grading` nếu lưu bản chấm thành CSV riêng.

## Kết quả mẫu

Đợt replay trong gói bàn giao có 9/9 lượt HTTP 201, gồm 6 lượt `answered` và 3 lượt `insufficient_evidence`. `DEV-01 M1` phục hồi sau HTTP 503. `DEV-18 M1` qua validation sau một lượt sửa output. Bảng CSV mẫu để trống điểm chờ người chấm.

`latency_ms` đo từ khi gửi POST đến khi FastAPI trả response trong TestClient. Với replay, số đo phản ánh pipeline cục bộ dùng phản hồi đã thu. Đợt này chưa đo độ trễ Gemini live.
