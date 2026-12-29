#include "Arduino.h"
#include <assert.h>
#include <iostream>
#include <algorithm>
unsigned long fake_ms=0,fake_pulse=1000;
int pwm_out[20]={},pin_out[20]={},pin_modes[20]={};
int attached_pin=-1,last_angle=-1;
float fake_temp=23.4f,fake_humidity=55.5f;
MockSerial Serial;
#include "../firmware/TerraExplorerV2/TerraExplorerV2.ino"
void advance(unsigned long ms){
    unsigned long target=fake_ms+ms;
    while(fake_ms<target){fake_ms+=10;loop();}
}
int main(){
    setup();
    assert(attached_pin==A2 && pin_modes[A0]==INPUT && pin_modes[A1]==OUTPUT);
    assert(pwm_out[5]==0 && pwm_out[6]==0);
    Serial.push('F');loop();assert(pwm_out[5]==180 && pwm_out[6]==180);
    Serial.room=0;advance(760);assert(!moving()); // watchdog still runs with no TX room
    Serial.room=64;advance(3500);
    assert(Serial.output.find("T2,")!=std::string::npos);
    std::string line=Serial.output.substr(0,Serial.output.find('\n'));
    // prefix + sequence + X/Y/heading + climate x2 + 11 directions
    assert(std::count(line.begin(),line.end(),',')==17);
    assert(line.find(",15:172")!=std::string::npos);
    assert(line.find(",165:172")!=std::string::npos);
#if ENABLE_DHT11
    assert(line.find(",234,555,")!=std::string::npos);
#else
    assert(line.find(",-,-,")!=std::string::npos);
#endif
    Serial.push('L');loop();assert(moving() && pwmLeft<0 && pwmRight>0);
    Serial.push('S');loop();assert(!moving());
    // No echo must not become zero centimetres or a fabricated max range.
    Serial.output.clear();fake_pulse=0;advance(6200);
    assert(Serial.output.find(",15:-")!=std::string::npos);
    std::cout<<"Firmware mock OK (DHT "<<ENABLE_DHT11<<")\n";
}
