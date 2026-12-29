/*
 * TerraExplorer V2, UNO / Sensor Shield.
 * Derived from the functioning TerraExplorer.ino (same motor pins and commands).
 * Serial 9600, HC-05 on COM connector (D0 RX / D1 TX).
 * Manual control only. Measurements are emitted only after a complete stopped scan.
 */
#include <Arduino.h>
#include <Servo.h>
#include <math.h>
#include <stdio.h>
#include <stdarg.h>
#ifndef ENABLE_DHT11
#define ENABLE_DHT11 0  // 1 only after confirming wiring and installing DHT sensor library.
#endif
#if ENABLE_DHT11
#include <DHT.h>
DHT dht(3, DHT11);
#endif

const uint8_t in1=2, in2=4, in3=7, in4=8, ena=5, enb=6, buzzerPin=11;
const uint8_t servoPin=A2, trigPin=A1, echoPin=A0;
const uint8_t FIRST_ANGLE=15, LAST_ANGLE=165, STEP_ANGLE=15;
const uint8_t N=(LAST_ANGLE-FIRST_ANGLE)/STEP_ANGLE+1;
const uint16_t SETTLE_MS=220, STOP_SETTLE_MS=220, WATCHDOG_MS=750;
const float WHEEL_BASE_M=.18f, MAX_SPEED_M_S=.25f; // provisional; calibrate!
Servo scanner;
int pwmLeft=0, pwmRight=0;
float x=0, y=0, theta=0;
unsigned long lastPose=0, lastCommand=0, scanSince=0, readyAfter=0;
bool scanActive=false;
uint8_t scanIndex=0;
int16_t ranges[N]; // millimetres, -1 = no valid echo
uint32_t seq=0;
char pending[384];
size_t pendingLen=0, pendingPos=0;
int16_t temp10=-32768, hum10=-32768; // missing, including when DHT disabled
unsigned long lastDht=0;
bool dhtAttempted=false;

bool moving(){return pwmLeft!=0 || pwmRight!=0;}
void updatePose(){
  unsigned long now=millis();
  float dt=(now-lastPose)*.001f;
  lastPose=now;
  float vl=MAX_SPEED_M_S*pwmLeft/255.0f, vr=MAX_SPEED_M_S*pwmRight/255.0f;
  float v=(vr+vl)*.5f,w=(vr-vl)/WHEEL_BASE_M;
  float mid=theta+w*dt*.5f;
  x+=v*cos(mid)*dt; y+=v*sin(mid)*dt; theta+=w*dt;
  while(theta>PI)theta-=2*PI;
  while(theta< -PI)theta+=2*PI;
}
void beginScan(){
  scanIndex=0;
  scanner.write(FIRST_ANGLE);
  scanSince=millis();
  scanActive=true;
}
void setMotors(int left,int right){
  if(left==pwmLeft && right==pwmRight)return;
  updatePose();
  bool was=moving();
  analogWrite(ena,0); analogWrite(enb,0);
  digitalWrite(in1,left>0); digitalWrite(in2,left<0);
  digitalWrite(in3,right>0); digitalWrite(in4,right<0);
  analogWrite(ena,abs(left)); analogWrite(enb,abs(right));
  pwmLeft=left;pwmRight=right;
  if(!was && moving()){
    scanActive=false;
    scanner.write(90);
  }else if(was && !moving()){
    // Let the chassis settle before associating multiple directions with one pose.
    scanActive=false; readyAfter=millis()+STOP_SETTLE_MS;
  }
}
void stopMotors(){setMotors(0,0);}
void readCommands(){
  // Bound processing so malformed input cannot indefinitely delay a watchdog check.
  for(uint8_t count=0;count<32 && Serial.available()>0; ++count){
    char c=Serial.read();
    switch(c){
      case 'F':setMotors(180,180);break;
      case 'B':setMotors(-180,-180);break;
      case 'L':setMotors(-180,180);break;
      case 'R':setMotors(180,-180);break;
      case 'G':setMotors(100,220);break;
      case 'H':setMotors(220,100);break;
      case 'J':setMotors(-100,-220);break;
      case 'I':setMotors(-220,-100);break;
      case 'S':case 'E':stopMotors();break;
      case 'Y':tone(buzzerPin,1000,150);continue;
      default:continue;
    }
    lastCommand=millis();
  }
}
int16_t readRange(){
  digitalWrite(trigPin,LOW); delayMicroseconds(2);
  digitalWrite(trigPin,HIGH); delayMicroseconds(10);
  digitalWrite(trigPin,LOW);
  unsigned long t=pulseIn(echoPin,HIGH,25000UL);
  // 0.343 mm/us, nominal speed of sound; no fabricated maximum range.
  long mm=lroundf(t*.343f*.5f);
  return mm>=20 && mm<=4000 ? (int16_t)mm : -1;
}
void readClimate(){
#if ENABLE_DHT11
  unsigned long now=millis();
  if(dhtAttempted && now-lastDht<2000)return;
  dhtAttempted=true;lastDht=now;
  float h=dht.readHumidity(),t=dht.readTemperature();
  temp10=(!isnan(t)&&t>=0&&t<=50)?(int16_t)lroundf(t*10):-32768;
  hum10=(!isnan(h)&&h>=0&&h<=100)?(int16_t)lroundf(h*10):-32768;
#endif
}
bool appendf(const char* format,...){
  if(pendingLen>=sizeof(pending))return false;
  va_list args;va_start(args,format);
  int n=vsnprintf(pending+pendingLen,sizeof(pending)-pendingLen,format,args);
  va_end(args);
  if(n<0 || size_t(n)>=sizeof(pending)-pendingLen){pendingLen=pendingPos=0;return false;}
  pendingLen+=n;return true;
}
bool appendOptional(int16_t v){return v==-32768?appendf(",-"):appendf(",%d",v);}
void queueScan(){
  // Do not replace a partly transmitted line. If still busy, omit this scan.
  if(pendingPos<pendingLen)return;
  pendingLen=pendingPos=0;
  ++seq;
  if(!appendf("T2,%lu,%ld,%ld,%ld",(unsigned long)seq,
       (long)lroundf(x*1000),(long)lroundf(y*1000),(long)lroundf(theta*18000.0f/PI)))return;
  if(!appendOptional(temp10)||!appendOptional(hum10))return;
  for(uint8_t i=0;i<N;i++){
    uint8_t angle=FIRST_ANGLE+i*STEP_ANGLE;
    if(ranges[i]<0){if(!appendf(",%u:-",unsigned(angle)))return;}
    else {if(!appendf(",%u:%d",unsigned(angle),ranges[i]))return;}
  }
  appendf("\n");
}
void pumpSerial(){
  if(pendingPos>=pendingLen)return;
  int room=Serial.availableForWrite();
  if(room>0){
    size_t n=pendingLen-pendingPos;
    if(n>(size_t)room)n=(size_t)room;
    if(n>16)n=16;
    pendingPos+=Serial.write((const uint8_t*)pending+pendingPos,n);
  }
}
void updateScanner(){
  if(moving())return;
  if(!scanActive){
    if((int32_t)(millis()-readyAfter)>=0)beginScan();
    return;
  }
  if(millis()-scanSince<SETTLE_MS)return;
  ranges[scanIndex]=readRange();
  ++scanIndex;
  if(scanIndex==N){
    // DHT is read while motors are stopped, no network or motor logic inside it.
    readClimate();
    queueScan();
    scanActive=false;readyAfter=millis();
  }else{
    scanner.write(FIRST_ANGLE+scanIndex*STEP_ANGLE);
    scanSince=millis();
  }
}
void setup(){
  pinMode(ena,OUTPUT);pinMode(enb,OUTPUT);
  digitalWrite(ena,LOW);digitalWrite(enb,LOW);
  pinMode(in1,OUTPUT);pinMode(in2,OUTPUT);pinMode(in3,OUTPUT);pinMode(in4,OUTPUT);
  digitalWrite(in1,LOW);digitalWrite(in2,LOW);digitalWrite(in3,LOW);digitalWrite(in4,LOW);
  pinMode(buzzerPin,OUTPUT);
  pinMode(trigPin,OUTPUT);digitalWrite(trigPin,LOW);pinMode(echoPin,INPUT);
  Serial.begin(9600);scanner.attach(servoPin);scanner.write(90);
#if ENABLE_DHT11
  dht.begin();
#endif
  lastPose=lastCommand=millis();readyAfter=millis()+STOP_SETTLE_MS;
  tone(buzzerPin,1000,150);
}
void loop(){
  updatePose();
  if(moving() && millis()-lastCommand>=WATCHDOG_MS)stopMotors();
  readCommands();
  updateScanner();
  pumpSerial();
}
