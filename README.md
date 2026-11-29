# Steven Video Sync V2
Windows: cài Python 3.11+ và FFmpeg (`winget install Gyan.FFmpeg`), rồi bấm đúp `Chay_App.bat`. Lần đầu file tự tạo môi trường và cài thư viện, sau đó tự mở trình duyệt tại http://127.0.0.1:7860. Chạy tay: `pip install -r requirements.txt` rồi `python app.py`.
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

## Bộ mã hoá (card NVIDIA)
Ô "Bộ mã hoá": Tự động (mặc định), CPU, hoặc Card NVIDIA (NVENC). Tự động sẽ thử mã hoá nhỏ bằng card NVIDIA, dùng được thì dùng, không thì chạy CPU; nếu card lỗi giữa chừng thì tự chuyển sang CPU. Cần card NVIDIA đời GTX 10 trở lên, driver mới và FFmpeg có NVENC (bản `winget install Gyan.FFmpeg` có sẵn). Zoom/pan và crossfade vẫn tính bằng CPU, card chỉ làm phần mã hoá video nên mức tăng tốc vừa phải. Chưa thử trên máy có card NVIDIA thật.

## Tạo file cài đặt (Windows)
Cài Inno Setup 6 (miễn phí), đặt `Steven_Video_Sync.iss` cùng thư mục với `app.py` và `Chay_App.bat`, mở file .iss rồi bấm Build > Compile. Kết quả: `Output\Steven_Video_Sync_Setup.exe`. Bộ cài chép app vào `%LOCALAPPDATA%\Steven Video Sync`, tạo shortcut Start Menu/Desktop, kiểm tra Python và FFmpeg. Thư viện Python vẫn được tải ở lần chạy đầu (cần Internet). Chưa chạy thử trên Windows.

## Hiệu ứng hình ảnh và âm thanh (chọn trong giao diện, áp dụng cho cả video)
- **Chỉnh màu:** Điện ảnh (xanh ngọc - cam), Grimdark (tối, ấm), Đen trắng, Sepia, Lạnh, Ấm.
- **Vignette** (tối viền), **Hạt phim / nhiễu điện ảnh:** mức Nhẹ, Vừa, Mạnh.
- **Sương mù, Tàn lửa bay, Bụi / tro tàn:** vẽ bằng code, không cần tải thêm file nào. Lớp phủ lặp liền mạch mỗi 20 giây, trộn kiểu screen lên video (nền đen thì trong suốt). Kích thước hạt tỉ lệ theo độ phân giải.
- **Nền mờ:** ảnh lệch tỉ lệ khung hình sẽ có nền là chính ảnh đó làm mờ, thay cho viền đen. Ảnh đúng tỉ lệ thì bỏ qua.
- **Nhạc nền:** chọn file MP3/WAV, chỉnh âm lượng (% so với giọng), tick "tự hạ nhạc khi có giọng đọc" (ducking). Nhạc ngắn hơn video sẽ tự lặp. Nút "Xuất không âm thanh" bỏ cả nhạc nền.
Các hiệu ứng hình (màu, vignette, hạt, lớp phủ) và phụ đề được xử lý trong một lượt mã hoá cuối nên xuất lâu hơn. Riêng nhạc nền thì hình vẫn ghép thẳng, không mã hoá lại. Thứ tự áp dụng: chỉnh màu, lớp phủ, vignette, hạt phim, phụ đề.

## Xem thử trước khi xuất
Nút **XEM THỬ** dựng nhanh một đoạn ngắn (5 đến 30 giây, bắt đầu từ giây bạn nhập) ở độ phân giải thấp (640x360 hoặc 360x640), có đủ hiệu ứng hình, phụ đề, nhạc nền và xử lý âm thanh đang chọn. Đổi cài đặt rồi bấm lại để so sánh, ưng mới bấm Xuất. Đoạn xem thử bắt đầu giữa một cảnh thì chuyển động zoom/pan vẫn đúng tiến độ của cảnh đó.

## Xử lý âm thanh
- **Lọc ồn giọng đọc:** Nhẹ, Vừa, Mạnh (cắt tiếng ù thấp và giảm nhiễu nền). Mạnh quá có thể làm giọng nghe "kim loại".
- **Siêu trầm (bass):** 0 đến 20 dB, tăng tần số thấp quanh 70 Hz.
- **Độ lớn giọng đọc:** -10 đến +20 dB.
- **Chuẩn hoá âm lượng:** -16 LUFS (chuẩn YouTube, TikTok) hoặc -14 LUFS (to hơn). Chuẩn hoá chạy 2 lượt trên bản trộn cuối (giọng + nhạc nền) nên sát mức mục tiêu; luôn có bộ chặn đỉnh để tránh vỡ tiếng.
Thứ tự: lọc ồn, bass, độ lớn, trộn nhạc nền, chuẩn hoá, chặn đỉnh. Chỉ xử lý âm thanh thì hình vẫn ghép thẳng, không mã hoá lại.
