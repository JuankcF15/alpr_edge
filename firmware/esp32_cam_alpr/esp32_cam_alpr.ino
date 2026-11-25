#include "WiFi.h"
#include "esp_camera.h"
#include "HTTPClient.h"

// ================= VARIABLES A CONFIGURAR =================
//const char* ssid = "FIBRAZO-8891D0";
//const char* password = "45552647";

//const char* ssid = "FABLAB-UdeC2";
//const char* password = "3Dprint2026*";

//const char* ssid = "UNICARTAGENA OFICIAL";
//const char* password = "";

const char* ssid = "faibel";
const char* password = "12345678";

//const char* ssid = "edge 40 neo_1929";
//const char* password = "antilope123";

//String serverName = "http://192.168.1.137:8000/upload";
String serverName = "http://10.42.0.1:8000/upload";
// ==========================================================

// Configuración de pines para el modelo estándar AI Thinker
#define PWDN_GPIO_NUM     32
#define RESET_GPIO_NUM    -1
#define XCLK_GPIO_NUM      0
#define SIOD_GPIO_NUM     26
#define SIOC_GPIO_NUM     27
#define Y9_GPIO_NUM       35
#define Y8_GPIO_NUM       34
#define Y7_GPIO_NUM       39
#define Y6_GPIO_NUM       36
#define Y5_GPIO_NUM       21
#define Y4_GPIO_NUM       19
#define Y3_GPIO_NUM       18
#define Y2_GPIO_NUM        5
#define VSYNC_GPIO_NUM    25
#define HREF_GPIO_NUM     23
#define PCLK_GPIO_NUM     22

void setup() {
  Serial.begin(115200);
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false); // Evita microcortes y baja la latencia en Hotspot
  WiFi.begin(ssid, password);

  Serial.print("Conectando al Wi-Fi");
  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    Serial.print(".");
  }
  Serial.println("\nConectado. IP: " + WiFi.localIP().toString());

  // Configuración de la cámara
  camera_config_t config;
  config.ledc_channel = LEDC_CHANNEL_0;
  config.ledc_timer = LEDC_TIMER_0;
  config.pin_d0 = Y2_GPIO_NUM;
  config.pin_d1 = Y3_GPIO_NUM;
  config.pin_d2 = Y4_GPIO_NUM;
  config.pin_d3 = Y5_GPIO_NUM;
  config.pin_d4 = Y6_GPIO_NUM;
  config.pin_d5 = Y7_GPIO_NUM;
  config.pin_d6 = Y8_GPIO_NUM;
  config.pin_d7 = Y9_GPIO_NUM;
  config.pin_xclk = XCLK_GPIO_NUM;
  config.pin_pclk = PCLK_GPIO_NUM;
  config.pin_vsync = VSYNC_GPIO_NUM;
  config.pin_href = HREF_GPIO_NUM;
  config.pin_sscb_sda = SIOD_GPIO_NUM;
  config.pin_sscb_scl = SIOC_GPIO_NUM;
  config.pin_pwdn = PWDN_GPIO_NUM;
  config.pin_reset = RESET_GPIO_NUM;
  config.xclk_freq_hz = 20000000;
  config.pixel_format = PIXFORMAT_JPEG;

  // Ajuste de calidad y tamaño para fluidez en campo
  if (psramFound()) {
    config.frame_size = FRAMESIZE_VGA; // 640x480
    config.jpeg_quality = 18;          // Menor peso por foto sin perder legibilidad OCR
    config.fb_count = 1;
  } else {
    config.frame_size = FRAMESIZE_SVGA;
    config.jpeg_quality = 18;
    config.fb_count = 1;
  }

  esp_err_t err = esp_camera_init(&config);
  if (err != ESP_OK) {
    Serial.printf("Error al iniciar la cámara: 0x%x\n", err);
    return;
  }

  // Corregir efecto espejo por hardware
  sensor_t * s = esp_camera_sensor_get();
  if (s != NULL) {
    s->set_hmirror(s, 1);
  }
}

void loop() {
  if (WiFi.status() == WL_CONNECTED) {
    // 1. Medir tiempo de captura en microsegundos -> milisegundos
    unsigned long tInicioCap = micros();
    camera_fb_t * fb = esp_camera_fb_get();
    unsigned long tFinCap = micros();
    float tCapturaMs = (tFinCap - tInicioCap) / 1000.0;

    if (!fb) {
      Serial.println("Error al capturar la imagen");
      delay(100);
      return;
    }

    // 2. Construir el cuerpo de la petición Multipart
    String head = "--Boundary\r\nContent-Disposition: form-data; name=\"file\"; filename=\"captura.jpg\"\r\nContent-Type: image/jpeg\r\n\r\n";
    String tail = "\r\n--Boundary--\r\n";
    uint32_t totalLen = head.length() + fb->len + tail.length();

    // 3. Configurar cliente HTTP con timeout corto
    WiFiClient client;
    client.setTimeout(1500);

    if (client.connect(serverName.substring(7, serverName.indexOf(":", 7)).c_str(), 8000)) {
      client.println("POST /upload HTTP/1.1");
      client.println("Host: " + serverName.substring(7));
      client.println("X-Capture-Ms: " + String(tCapturaMs, 2)); // Tiempo de captura de la ESP32
      client.println("Content-Length: " + String(totalLen));
      client.println("Content-Type: multipart/form-data; boundary=Boundary");
      client.println();

      client.print(head);
      client.write(fb->buf, fb->len);
      client.print(tail);

      String response = client.readStringUntil('\r');
      Serial.printf("Cap: %.2f ms | %s\n", tCapturaMs, response.c_str());

      client.stop();
    } else {
      Serial.println("Error al conectar con el servidor backend");
    }

    // 4. Liberar el buffer de la cámara
    esp_camera_fb_return(fb);
  }

  // Pausa ideal para Hotspot local sin saturar sockets TCP
  delay(100);
}