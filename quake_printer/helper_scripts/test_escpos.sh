#!/bin/bash

# Инициализация принтера (ESC @)
INIT='\x1B\x40'

# Выравнивание по центру (ESC a 1)
CENTER='\x1B\x61\x01'

# Жирный текст включить (ESC E 1)
BOLD_ON='\x1B\x45\x01'

# Жирный текст выключить (ESC E 0)
BOLD_OFF='\x1B\x45\x00'

# Обычное выравнивание по левому краю (ESC a 0)
LEFT='\x1B\x61\x00'

# Частичная обрезка бумаги (GS V 1)
CUT='\x1D\x56\x41'

# Собираем данные и отправляем на принтер (например, по сети на порт 9100 или на USB устройство /dev/usb/lp0)
(
    printf "$INIT"
    printf "$CENTER"
    printf "$BOLD_ON"
    echo "MY SHOP"
    printf "$BOLD_OFF"
    printf "$LEFT"
    echo "--------------------------------"
    echo "Item 1            $10.00"
    echo "Item 2            $15.00"
    echo "--------------------------------"
    echo "Total             $25.00"
    echo ""
    printf "$CUT"
) 
