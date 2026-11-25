#include <Adafruit_TinyUSB.h>

// --- НАСТРОЙКА ПИНОВ ---
const int pinX = 26;         
const int pinY = 27;         
const int pinMouseBtnRight = 15; 
const int pinMouseBtnMiddle = 14; 
const int pinMouseBtnLeft = 13;

const int pinKey1 = 2;       
const int pinKey2 = 3;       
const int pinKey3 = 4;
const int pinKey4 = 5;       

// --- ПЕРЕМЕННЫЕ КАЛИБРОВКИ ---
int centerX = 512;
int centerY = 512;

const int minX = 0,  maxX = 1023;
const int minY = 0,  maxY = 1023;
const int deadZone = 50; 

const float maxSpeed = 20.0; 

// Переменные для отслеживания предыдущего состояния
uint8_t prev_mouse_buttons = 0;
uint8_t prev_buttons_mask = 0;

// Таймеры для независимого опроса
unsigned long last_mouse_time = 0;
unsigned long last_key_time = 0;

// Переменные для стабильного антидребезга кнопок клавиатуры
uint8_t stable_buttons_mask = 0;
uint8_t debounce_buttons_mask = 0;
unsigned long last_debounce_time = 0;
const unsigned long DEBOUNCE_DELAY = 8; // Время фильтрации дребезга в мс

// --- КОНФИГУРАЦИЯ USB HID ДЕСКРИПТОРА ---
uint8_t const desc_hid_report[] = {
  TUD_HID_REPORT_DESC_KEYBOARD( HID_REPORT_ID(1) ),
  TUD_HID_REPORT_DESC_MOUSE   ( HID_REPORT_ID(2) )
};

Adafruit_USBD_HID usb_hid;

void setup() {
  pinMode(pinMouseBtnLeft, INPUT_PULLUP);
  pinMode(pinMouseBtnRight, INPUT_PULLUP);
  pinMode(pinMouseBtnMiddle, INPUT_PULLUP);
  pinMode(pinKey1, INPUT_PULLUP);
  pinMode(pinKey2, INPUT_PULLUP);
  pinMode(pinKey3, INPUT_PULLUP);
  pinMode(pinKey4, INPUT_PULLUP);

  usb_hid.setPollInterval(2);
  usb_hid.setReportDescriptor(desc_hid_report, sizeof(desc_hid_report));
  usb_hid.begin();

  while ( !TinyUSBDevice.mounted() ) {
    delay(1);
  }

  // --- АВТОМАТИЧЕСКАЯ КАЛИБРОВКА ЦЕНТРА ---
  delay(1000); 
  
  long sumX = 0;
  long sumY = 0;
  const int samples = 100; 

  for (int i = 0; i < samples; i++) {
    sumX += analogRead(pinX);
    sumY += analogRead(pinY);
    delay(5);
  }
  
  centerX = sumX / samples;
  centerY = sumY / samples;
}

void loop() {
  // УДАЛЕНО: Проверка ready() на самом входе, блокировавшая чтение кнопок.
  unsigned long current_time = millis();

  // =========================================================================
  // 1. ОПРОС ФИЗИЧЕСКИХ КНОПОК КЛАВИАТУРЫ И АНТИДРЕБЕЗГ (Каждые 2 мс)
  // =========================================================================
  if (current_time - last_key_time >= 2) {
    last_key_time = current_time;

    uint8_t raw_buttons_mask = 0;
    if (digitalRead(pinKey1) == LOW) raw_buttons_mask |= (1 << 0);
    if (digitalRead(pinKey2) == LOW) raw_buttons_mask |= (1 << 1);
    if (digitalRead(pinKey3) == LOW) raw_buttons_mask |= (1 << 2);
    if (digitalRead(pinKey4) == LOW) raw_buttons_mask |= (1 << 3);

    // Алгоритм аппаратного антидребезга по таймеру
    if (raw_buttons_mask != debounce_buttons_mask) {
      last_debounce_time = current_time;
      debounce_buttons_mask = raw_buttons_mask;
    }

    if ((current_time - last_debounce_time) >= DEBOUNCE_DELAY) {
      stable_buttons_mask = raw_buttons_mask;
    }
  }

  // =========================================================================
  // 2. ОТПРАВКА ДАННЫХ В USB (Когда HID-движок свободен)
  // =========================================================================
  if ( usb_hid.ready() ) {
    
    // ОТПРАВКА КЛАВИАТУРЫ (Приоритет на изменение состояния кнопок)
    if (stable_buttons_mask != prev_buttons_mask) {
      uint8_t keycode[6] = { 0, 0, 0, 0, 0, 0 };
      int keyCount = 0;

      if (stable_buttons_mask & (1 << 0)) if (keyCount < 6) keycode[keyCount++] = HID_KEY_W;
      if (stable_buttons_mask & (1 << 1)) if (keyCount < 6) keycode[keyCount++] = HID_KEY_A;
      if (stable_buttons_mask & (1 << 2)) if (keyCount < 6) keycode[keyCount++] = HID_KEY_S;
      if (stable_buttons_mask & (1 << 3)) if (keyCount < 6) keycode[keyCount++] = HID_KEY_D;

      if (usb_hid.keyboardReport(1, 0, keycode)) {
        prev_buttons_mask = stable_buttons_mask;
      }
    }
    
    // ОТПРАВКА МЫШИ (По таймеру каждые 4 мс, чтобы не забивать буфер)
    else if (current_time - last_mouse_time >= 4) {
      last_mouse_time = current_time;

      int valX = analogRead(pinX);
      int valY = analogRead(pinY);

      valX = constrain(valX, minX, maxX);
      valY = constrain(valY, minY, maxY);

      float normX = 0;
      if (abs(valX - centerX) > deadZone) {
        if (valX > centerX) normX = (float)(valX - centerX) / (maxX - centerX);
        else                normX = (float)(valX - centerX) / (centerX - minX);
      }

      float normY = 0;
      if (abs(valY - centerY) > deadZone) {
        if (valY > centerY) normY = (float)(valY - centerY) / (maxY - centerY); 
        else                normY = -(float)(centerY - valY) / (centerY - minY);  
      }

      int8_t deltaX = (int8_t)(-(normX) * maxSpeed);
      int8_t deltaY = (int8_t)((normY) * maxSpeed);

      uint8_t mouse_buttons = 0;
      if (digitalRead(pinMouseBtnLeft) == LOW)   mouse_buttons |= MOUSE_BUTTON_LEFT;
      if (digitalRead(pinMouseBtnRight) == LOW)  mouse_buttons |= MOUSE_BUTTON_RIGHT;
      if (digitalRead(pinMouseBtnMiddle) == LOW) mouse_buttons |= MOUSE_BUTTON_MIDDLE; 

      if (deltaX != 0 || deltaY != 0 || mouse_buttons != prev_mouse_buttons) {
        if (usb_hid.mouseReport(2, mouse_buttons, deltaX, deltaY, 0, 0)) {
          prev_mouse_buttons = mouse_buttons;
        }
      }
    }
  }
}
