# Steven Video Sync V2
Windows: cài Python 3.11+ và FFmpeg (ffmpeg, ffprobe trong PATH). Mở terminal tại thư mục này, chạy `pip install -r requirements.txt`, sau đó `python app.py`. Mở địa chỉ localhost được in ra.
Colab: đưa mã nguồn lên GitHub (repo `Video_Sync`), mở `Steven_Video_Sync_Colab.ipynb` từ GitHub trong Colab, chạy 2 ô theo thứ tự và mở link `gradio.live` được in ra. Link Gradio share là link công khai có thời hạn; không chia sẻ link hoặc upload nội dung nhạy cảm.

## Luồng làm việc
images.zip (hoặc thư mục ảnh) + voice (MP3/WAV) + subtitle.srt (+ script.txt, tùy chọn) → Python đọc SRT, đối chiếu kịch bản, tính thời gian hiển thị từng ảnh → FFmpeg (hiệu ứng, chuyển cảnh, ghép âm thanh) → MP4.

## Cách tạo timeline
Ảnh đưa vào bằng file ZIP hoặc chọn cả thư mục ảnh (ô "hoặc Thư mục ảnh"). Ảnh được xếp theo tên (g1, g2, … g10 theo số).
1. **Tự động từ SRT (không cần script.txt):** nếu tên ảnh có dạng `g001-0_0_0-0_0_3.png` (giờ_phút_giây bắt đầu - kết thúc), chương trình lấy mốc đổi ảnh từ tên ảnh rồi bám vào câu SRT bắt đầu ở giây đó. Nếu tên ảnh không theo dạng này nhưng số ảnh bằng số câu SRT thì mỗi ảnh ứng với một câu SRT. Còn lại thì báo lỗi kèm số liệu.
2. **Tự động từ SRT + script.txt:** mỗi ảnh ứng với một đoạn kịch bản (chia theo dòng trống, hoặc theo từng dòng nếu không khớp số ảnh). Chương trình so khớp từ trong script với từ trong SRT để tìm mốc đổi ảnh, lệch chữ nhẹ vẫn chạy.
Với cả hai cách trên, bấm "Kiểm tra / tạo timeline" để xem bảng và tải `scenes.json` tự tạo về chỉnh tay nếu cần.
3. **Thủ công (scenes.json):** nếu có file JSON thì dùng JSON, bỏ qua SRT/script. JSON là danh sách cảnh theo thứ tự, start/end dạng HH:MM:SS.mmm hoặc số giây. Cảnh đầu bắt đầu 0, các cảnh nối liền (khe hở giữa hai cảnh được tự nối: ảnh trước giữ đến khi cảnh sau bắt đầu; chồng lấn thì báo lỗi), cảnh cuối khớp âm thanh trong 0.1 giây. Tên ảnh phải khớp JSON; tên g001_HH-MM-SS-mmm_HH-MM-SS-mmm.png được kiểm tra chéo. Ảnh ZIP có thể nằm trong thư mục con, không trùng basename.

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

Hiệu ứng trong JSON: `none`, `zoom_in`, `zoom_out`, `pan_left`, `pan_right`, `pan_up`, `pan_down`, `fade`, hoặc kết hợp một chuyển động với fade, ví dụ `zoom_in+fade`. Fade là chuyển cảnh mờ chồng (crossfade) 0.4 giây, không có nháy đen: ảnh cũ nhạt dần trong lúc ảnh mới hiện dần, chính giữa lúc chuyển là mốc đổi ảnh nên timeline và giọng đọc không lệch. Ranh giới nào có một trong hai cảnh gắn `fade` thì được làm mờ, các ranh giới khác cắt thẳng. Cảnh đầu và cảnh cuối của video không bị mờ từ/về màu đen. Có thêm độ phân giải 1280×720.
SRT cũng dùng để chèn phụ đề vào video (tùy chọn). Có hai nút xuất: "Xuất MP4 có âm thanh" và "Xuất MP4 không âm thanh" (vẫn cần file giọng đọc để tính thời lượng timeline). Nút "Tải video MP4 về máy" sáng lên sau khi xuất xong và tải thẳng về máy.

## Test
test.zip, test.mp3, scenes.json (chế độ JSON) hoặc test.srt + script.txt (chế độ tự tạo) tạo video 4 giây với ảnh màu và âm thanh thử, không phải lời thoại thật. test_output.mp4 là kết quả render JSON. Đã render và kiểm tra trong môi trường Linux: tự tạo timeline từ SRT + script, WAV, fade, ngang và dọc, chèn phụ đề. Chưa chạy trên Colab/Windows, chưa thử video dài.

## Tốc độ xuất
Ô "Tốc độ / chất lượng": Nhanh (mặc định), Cân bằng, Đẹp (chậm). Các cảnh được dựng song song theo số lõi CPU. Không bật crossfade và không chèn phụ đề thì video ghép thẳng không mã hoá lại nên nhanh nhất; bật crossfade hoặc phụ đề thì mã hoá một lượt cuối.
