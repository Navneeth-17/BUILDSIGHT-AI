from ultralytics import YOLO

# Load a pretrained YOLO model
model = YOLO("yolov8n.pt")

# Test on one image from our dataset
results = model.predict(
    source="data/raw/Construction-Hazard-Detection.v1i.yolov8/train/images",
    save=True,
    imgsz=640,
    conf=0.25,
    max_det=10
)

print("Prediction completed successfully!")