#pragma once
#include <cstdint>
struct FakeWire {
  uint8_t reg=0,value=0,data[256]{};
  int count=0,failWrite=-1,failRead=-1;
  void begin(int,int) {}
  void setClock(int) {}
  void setTimeOut(int) {}
  void beginTransmission(int) {count=0;}
  void write(uint8_t v) {if(count++) value=v;else reg=v;}
  uint8_t endTransmission(bool=true) {
    if(count==2) {if(reg==failWrite)return 2;data[reg]=value;}
    return 0;
  }
  int requestFrom(int,int) {return reg==failRead?0:1;}
  int read() {return data[reg];}
};
static FakeWire Wire;
