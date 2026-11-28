# Steven Video Sync V2
Windows: cài Python 3.11+ và FFmpeg (ffmpeg, ffprobe trong PATH). Mở terminal tại thư mục này, chạy `pip install -r requirements.txt`, sau đó `python app.py`. Mở địa chỉ localhost được in ra.
Colab: đưa mã nguồn lên GitHub (repo `Video_Sync`), mở `Steven_Video_Sync_Colab.ipynb` từ GitHub trong Colab, chạy 2 ô theo thứ tự và mở link `gradio.live` được in ra. Link Gradio share là link công khai có thời hạn; không chia sẻ link hoặc upload nội dung nhạy cảm.

## Luồng làm việc
images.zip + voice (MP3/WAV) + subtitle.srt + script.txt → Python đọc SRT, đối chiếu kịch bản, tính thời gian hiển thị từng ảnh → FFmpeg (hiệu ứng, chuyển cảnh, ghép âm thanh) → MP4.

## Hai cách tạo timeline
1. **Tự động (SRT + script.txt):** mỗi ảnh ứng với một đoạn kịch bản. Ảnh được xếp theo tên (g1, g2, … g10 theo số). Script chia đoạn theo dòng trống; nếu không khớp số ảnh thì chia theo từng dòng. Chương trình so khớp từ trong script với từ trong SRT để tìm mốc đổi ảnh (lệch chữ nhẹ vẫn chạy), bám sát mốc câu của SRT khi gần, làm tròn theo frame 30 FPS. Bấm "Kiểm tra / tạo timeline" để xem bảng và tải `scenes.json` tự tạo về chỉnh tay nếu cần.
2. **Thủ công (scenes.json):** nếu có file JSON thì dùng JSON, bỏ qua SRT/script. JSON là danh sách cảnh theo thứ tự, start/end dạng HH:MM:SS.mmm hoặc số giây. Cảnh đầu bắt đầu 0, các cảnh nối liền (khe hở giữa hai cảnh được tự nối: ảnh trước giữ đến khi cảnh sau bắt đầu; chồng lấn thì báo lỗi), cảnh cuối khớp âm thanh trong 0.1 giây. Tên ảnh phải khớp JSON; tên g001_HH-MM-SS-mmm_HH-MM-SS-mmm.png được kiểm tra chéo. Ảnh ZIP có thể nằm trong thư mục con, không trùng basename.

## Hỗ trợ
| Chức năng | Hỗ trợ |
|---|---|
| Ảnh đầu vào | PNG, JPG, JPEG, WEBP |
| Âm thanh | MP3, WAV |
| Timeline | scenes.json, hoặc tự tạo từ SRT + script.txt |
| Hiệu ứng | Zoom (zoom_in, zoom_out), Pan (pan_left, pan_right, pan_up, pan_down), Fade |
| Video ngang | 1920 × 1080 |
| Video dọc | 1080 × 1920 |
| Tốc độ khung hình | 30 FPS |

Hiệu ứng trong JSON: `none`, `zoom_in`, `zoom_out`, `pan_left`, `pan_right`, `pan_up`, `pan_down`, `fade`, hoặc kết hợp một chuyển động với fade, ví dụ `zoom_in+fade`. Fade làm cảnh sáng dần từ đen ở đầu và tối dần ở cuối (tối đa 0.4 giây, không quá 1/3 thời lượng cảnh), nên không làm lệch timeline. Có thêm độ phân giải 1280×720.
SRT cũng dùng để chèn phụ đề vào video (tùy chọn).

## Test
test.zip, test.mp3, scenes.json (chế độ JSON) hoặc test.srt + script.txt (chế độ tự tạo) tạo video 4 giây với ảnh màu và âm thanh thử, không phải lời thoại thật. test_output.mp4 là kết quả render JSON. Đã render và kiểm tra trong môi trường Linux: tự tạo timeline từ SRT + script, WAV, fade, ngang và dọc, chèn phụ đề. Chưa chạy trên Colab/Windows, chưa thử video dài.
