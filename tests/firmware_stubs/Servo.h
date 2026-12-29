#pragma once
#include <stdint.h>
extern int attached_pin,last_angle;
class Servo{
public:
    uint8_t attach(int pin){attached_pin=pin;return 1;}
    void write(int angle){last_angle=angle;}
};
