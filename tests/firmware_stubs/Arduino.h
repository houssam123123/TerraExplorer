#pragma once
#include <stdint.h>
#include <stddef.h>
#include <stdlib.h>
#include <deque>
#include <string>
#define HIGH 1
#define LOW 0
#define INPUT 0
#define OUTPUT 1
#define PI 3.1415926535897932384626433832795
#define A0 14
#define A1 15
#define A2 16
extern unsigned long fake_ms,fake_pulse;
extern int pwm_out[20],pin_out[20],pin_modes[20];
inline unsigned long millis(){return fake_ms;}
inline void pinMode(uint8_t p,uint8_t m){pin_modes[p]=m;}
inline void digitalWrite(uint8_t p,uint8_t v){pin_out[p]=v;}
inline void analogWrite(uint8_t p,int v){pwm_out[p]=v;}
inline void delayMicroseconds(unsigned int){}
inline unsigned long pulseIn(uint8_t,uint8_t,unsigned long){return fake_pulse;}
inline void tone(uint8_t,unsigned int,unsigned long){}
struct MockSerial{
    std::deque<char> input;
    std::string output;
    int room=64;
    void begin(unsigned long){}
    int available(){return int(input.size());}
    int read(){char c=input.front();input.pop_front();return c;}
    int availableForWrite(){return room;}
    size_t write(const uint8_t* buf,size_t n){output.append(reinterpret_cast<const char*>(buf),n);return n;}
    void push(char c){input.push_back(c);}
};
extern MockSerial Serial;
