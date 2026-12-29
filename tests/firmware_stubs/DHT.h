#pragma once
#define DHT11 11
extern float fake_temp,fake_humidity;
class DHT {
public:
    DHT(int,int){}
    void begin(){}
    float readTemperature(){return fake_temp;}
    float readHumidity(){return fake_humidity;}
};
