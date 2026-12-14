# NHnew Piper trên Kaggle

Notebook sử dụng bộ dữ liệu đã chuẩn bị trên Colab CPU, không nhận dạng lại audio.

1. Xác thực tài khoản Kaggle, mở notebook bằng File → Import Notebook và tải `Train_NHnew_Piper.ipynb`.
2. Gắn bộ dữ liệu đã chuẩn bị vào Input. ZIP đã kiểm tra có 113.208.519 byte, SHA256 `ba048f46a6abe30ca126cb72e0492c19026d53b0c30a62d5c71b053c66c4855c`. Đây là bộ 513 WAV và transcript, không phải ZIP audio nguồn khoảng 51 MB. Hỗ trợ cả ZIP lẫn dữ liệu do Kaggle tự giải nén.
3. Settings → Accelerator → GPU T4 x2; bật Internet. Trainer dùng một GPU. Chạy từ trên xuống; kiểm tra kỹ thuật hai vòng trước khi học dài.
4. Save Version → Save & Run All để chạy và lưu Output khi kết thúc. Mỗi phiên tự dừng sau khoảng sáu giờ, giữ ba checkpoint gần nhất trong `NHnew_Piper/NHnew_01/train/checkpoints`. Giới hạn thời gian được tính mới ở mỗi lần tiếp tục.
5. Tiếp tục phiên sau bằng cách gắn bộ dữ liệu gốc và Output của đúng một phiên trước vào Input, giữ `RUN_NAME`, cấu hình và transcript. Không gắn nhiều Output có cùng run. Nếu thay dữ liệu hoặc cấu hình, chọn `RUN_NAME` khác.

Chưa tìm được checkpoint NHnew gốc. Mặc định dùng checkpoint Lessac medium chính thức để học giọng NH từ audio; không tiếp tục học trực tiếp từ ONNX mẫu 4. Bộ dữ liệu có 513 câu/49,55 phút, trong đó 398 câu/37,51 phút đạt ngưỡng ASR để thử nghiệm; các transcript chưa được người xác minh. Cần nghe mẫu, soát tên riêng và dấu câu. Không bảo đảm tiếng Anh đúng hoặc hết mọi nhấn giọng bất thường chỉ nhờ dữ liệu tiếng Việt.

Kết quả ONNX, JSON và mẫu nghe thử ở thư mục `export`; ZIP có số epoch ở ngay `/kaggle/working` và có liên kết tải trong ô cuối. Checkpoint nằm riêng trong Output. Môi trường nghe thử ưu tiên Python 3.12, dùng virtualenv khi hệ thống thiếu ensurepip, giữ thư viện CPU riêng và giới hạn ONNX Runtime ở hai luồng. Notebook không thay model Cloud. Trainer khóa tại [OHF-Voice/piper1-gpl](https://github.com/OHF-Voice/piper1-gpl/tree/f75591b90419460f8ae6414389ebe313b6cfbe73); dữ liệu giọng không được đưa vào repo này.
