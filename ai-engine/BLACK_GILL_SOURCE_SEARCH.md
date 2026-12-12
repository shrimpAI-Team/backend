# Tìm ảnh cận mang có nhãn đáng tin — 2026-11-17

## Truy tìm bộ ảnh gốc của Đại học Nha Trang — 2026-11-18

- [Bài báo DOI 10.53818/jfst.02.2024.475](https://jfst.vn/index.php/ntu/article/view/475) công bố Bảng 1 gồm 125 ảnh đen mang và 75 ảnh tôm khỏe. Trang tạp chí, bản VJOL và [Crossref](https://api.crossref.org/works/10.53818/jfst.02.2024.475) chỉ dẫn tới PDF, chưa có liên kết tới bộ ảnh.
- [Trang nghiên cứu của tác giả](https://nd-hung.github.io/research/) xác nhận đề tài TR2022-13-03. [Kho GitHub có tên shrimp-diagnostic-system](https://github.com/nd-hung/shrimp-diagnostic-system) chứa ứng dụng phân loại ImageNet, chưa thấy tệp hoặc bản phát hành bộ ảnh.
- [Bài Đại học Cần Thơ năm 2021](https://ctujsvn.ctu.edu.vn/index.php/ctujsvn/article/view/3898) ghi đúng hai số lượng 125 và 75. [Trang thu thập được bài dẫn](https://sites.google.com/view/shrimp-image-collection/home) mời gửi ảnh, chưa thấy gói tải bộ dữ liệu. Số lượng trùng là đầu mối để hỏi nguồn gốc, chưa đủ xác định ảnh trùng.
- Chưa tải được ảnh gốc nên chưa chia tập hoặc so lại mô hình. Tác giả liên hệ `hungnd@ntu.edu.vn`. Khi xin dữ liệu, cần hỏi ảnh gốc trước tăng cường, nhãn, quyền sử dụng, mã cá thể/ao/lượt chụp và quan hệ với bộ Cần Thơ để kiểm tra tính độc lập.

## Rà nguồn bổ sung cho tôm sú — 2026-11-18

Chưa xác minh được bộ ảnh gốc có thể truy cập, có nhãn đen mang và đối chứng theo từng cá thể tôm sú. Chưa nhập ảnh hay chạy train/test mới. Các đầu mối ưu tiên:

| Nguồn | Kết quả rà |
|---|---|
| [Đại học Nha Trang, Nguyễn Đình Hưng và cộng sự (2024)](https://jfst.vn/index.php/ntu/article/view/475) | Bảng 1 ghi 125 ảnh đen mang và 75 ảnh tôm khỏe, bên cạnh các lớp đốm đen, đốm trắng và hoại tử cơ. Chưa thấy bộ ảnh gốc công khai. Tác giả liên hệ ghi trong bài là `hungnd@ntu.edu.vn`. |
| [KSE 2025, bảng II](https://kse2025.kse-conferences.org/wp-content/uploads/sites/10/2025/10/kse-2025-proceedings.pdf) | Báo cáo 401 ảnh đen mang, 283 ảnh tôm khỏe và 339 ảnh đốm trắng do chuyên gia gán nhãn. Chưa xác minh được loài từng ảnh, bộ tệp gốc hoặc quyền tái sử dụng. |
| [Đại học Cần Thơ và cộng sự (2020)](https://www.astesj.com/v05/i04/p86/) | Báo cáo 37 ảnh đen mang và 44 ảnh tôm khỏe do chuyên gia gán nhãn. Chưa thấy bộ ảnh gốc công khai hay bảng xác nhận loài từng ảnh. |
| [Jha và cộng sự, hình 1](https://ijmtst.com/volume11/issue01/IJMTST1101009PP01-08.pdf) và [Jayasinghe, ảnh 6.1–6.2](https://www.storre.stir.ac.uk/bitstream/1893/29450/1/Jayasinghe.pdf) | Có hình tôm sú hoặc mang tôm sú với chú thích dương và đối chứng. Đây là vài hình minh họa. Trong ảnh 6.1, nhóm đối chứng và nhóm mang đổi màu đến từ hai quốc gia khác nhau. Các hình này không đủ để đo tỷ lệ báo nhầm ngoài nguồn. |
| [Precision Aquatics CIFE](https://universe.roboflow.com/precision-aquatics-cife/black-gill-disease) và [CSIRO Black Tiger Prawn Segmentation](https://researchdata.edu.au/aquaculture-dataset-black-prawn-segmentation/3375162) | CIFE có nhãn phân loại nhưng chưa xác nhận tôm sú. CSIRO xác nhận tôm sú nhưng nhãn mô tả đường viền con tôm, không xác nhận tình trạng mang. |
| [Nghiên cứu ViT 2026](https://arxiv.org/pdf/2609.23397) | Bài ghi bộ ảnh được xây dựng chủ yếu từ ShrimpDiseaseImageBD đã có trong dự án. Chưa xác minh được tập ảnh tôm sú độc lập trong nguồn này. |

Khi có ảnh gốc và bảng nhãn, dùng mã cá thể và ao/lượt chụp để giữ riêng tập test, đối chiếu ảnh trùng hoặc gần trùng với curated_v1, rồi so recall đen mang và tỷ lệ báo nhầm của mô hình cũ và mới trên cùng tập ngoài nguồn. Giữ các ảnh đối chứng mang bình thường lẫn ảnh dễ nhầm như đốm trắng, vỏ phản sáng và vùng đầu sẫm.

## Kết quả

Chưa tìm được bộ ảnh mới đáp ứng đồng thời: nhìn rõ mang, nhãn bệnh có quy trình
xác nhận, quyền dùng cho huấn luyện rõ ràng và ảnh độc lập với dữ liệu hiện có.
**0 ảnh mới được chấp thuận nhập train; không chạy một đợt train mới và không
thay checkpoint.** Đây là kết quả tìm kiếm trong các nguồn đã kiểm tra, không
phải khẳng định không có dữ liệu phù hợp ở nơi khác.

## Nguồn đã kiểm tra

| Nguồn | Bằng chứng và quyết định |
|---|---|
| [Precision Aquatics CIFE / Roboflow](https://universe.roboflow.com/precision-aquatics-cife/black-gill-disease) | 862 ảnh, hai nhãn Infected-Shrimp/normal shrimp, CC BY 4.0. Trang chưa có mô tả phương pháp xác nhận nhãn, định nghĩa “infected”, mã cá thể hoặc chất lượng ảnh cận mang. Chờ xác minh; không coi tên workspace là chứng nhận lâm sàng. |
| [Dryad: Changes in transmission rates…](https://doi.org/10.5061/dryad.mw6m9068b) | Có dữ liệu PCR, soi mẫu mang và mã cá thể trong bảng số liệu. Danh sách phát hành gồm CSV/R và ZIP tham số mô hình, chưa có ảnh mẫu mang liên kết nhãn để train ảnh. Cần hỏi tác giả về ảnh gốc liên kết Sample/Shrimp_Number. |
| [Multiple Infections in Pacific White Shrimp…](https://epubs.icar.org.in/index.php/IJVASR/article/view/130699) | Ca tôm thẻ có đen mang, xét nghiệm và đồng nhiễm nấm/WSSV. Không có bộ ảnh gốc liên kết nhãn công khai trên trang; quyền tác giả thuộc tổ chức xuất bản. Cần xin dữ liệu và quyền sử dụng, không lấy hình bài báo gán thành ca “chỉ đen mang”. |
| [SEAFDEC, Diseases of penaeid shrimps](https://repository.seafdec.org.ph/bitstream/handle/10862/1510/aem16-2ndEd.pdf) | Tài liệu chuyên môn có hình minh họa mang; không phải bộ ảnh train có mã cá thể, đối chứng và nhãn từng ảnh. Dùng làm nguồn tham khảo, chưa nhập dataset. |
| [NOAA, Black Gill Disease](https://repository.library.noaa.gov/view/noaa/41180/noaa_41180_DS1.pdf) | Hình minh họa chuyên môn và mô tả bệnh; không phải tập ảnh độc lập được gán nhãn theo từng cá thể. Không cắt nhiều vùng của một hình rồi tính là nhiều ca bệnh. |
| [Saon110/bd-fish-disease-dataset](https://huggingface.co/datasets/Saon110/bd-fish-disease-dataset) | Dataset card khai báo phần tôm lấy từ Mendeley, nguồn đã dùng trong dự án. Không coi đây là nguồn quan sát độc lập mới; muốn dùng phải kiểm tra trùng và nguồn ảnh từng tệp trước. |

## Ý nghĩa của nhãn

Theo [DFO Canada](https://www.dfo-mpo.gc.ca/science/aah-saa/diseases-maladies/blgillsp-eng.html),
mang thâm/đen là biểu hiện có thể liên quan nhiều quá trình khác nhau. Nên phân
biệt nhãn **dấu hiệu mang sẫm/đen nhìn thấy được**, nhãn xác nhận bệnh/tổn thương,
và nhãn tác nhân được xét nghiệm. Không đồng nhất cả ba hoặc chỉ dùng màu đen
trên thân để suy ra đen mang.

## Dữ liệu cần xin để train tiếp

Ưu tiên liên hệ nhóm Dryad/Skidaway–University of Georgia, tác giả ca bệnh tại
State Referral Laboratory for Aquatic Animal Health hoặc người phát hành bộ CIFE.
Chỉ chuẩn bị yêu cầu; chưa gửi email/tin nhắn thay người dùng.

- Ảnh RGB nguyên bản chụp bên thân và cận vùng mang, có cả đối chứng dễ nhầm.
- Mã cá thể, lượt chụp/ao, loài đã xác nhận; các ảnh cùng cá thể phải cùng split.
- Nhãn biểu hiện và người xác nhận; bằng chứng soi mô/PCR nếu có, kèm liên kết
  đến đúng cá thể. PCR tác nhân không tự xác nhận mọi nhãn tổn thương đen mang.
- Chỉ rõ đồng nhiễm và nguyên nhân chưa xác định; tránh ép tất cả vào một lớp bệnh.
- Quyền dùng cho huấn luyện/đánh giá và công bố trong khóa luận; nguồn/trích dẫn.
- Giữ riêng tập ảnh từ nguồn/ao chưa dùng cho train trước khi điều chỉnh model.

Manifest đầu vào mẫu: `disease_data/black_gill_verified_intake/manifest_template.csv`.
Ảnh thiếu bằng chứng hoặc quyền sử dụng giữ ở trạng thái chờ rà soát, không được
tự nhận nhãn bằng model hiện tại. Không tăng số lượng bệnh nhân bằng augmentation.
