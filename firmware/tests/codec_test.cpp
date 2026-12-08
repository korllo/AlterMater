// c++ -std=c++17 -Ifirmware/tests/fakes firmware/tests/codec_test.cpp -o codec_test
#include <cmath>
#include <cassert>
#include <algorithm>
static int constrain(int v,int lo,int hi){return std::min(hi,std::max(lo,v));}
static void delay(int){}
struct Print {
  template<class... T> void printf(const char*,T...) {}
  void println() {}
};
#include "../tfx1/audio/es8311.h"
int main() {
  assert(es8311::present() && es8311::begin());
  assert(Wire.data[0x0d]==1);
  assert(es8311::volume(29) && Wire.data[0x32]==0xA9);
  Wire.failWrite=0x12; assert(!es8311::begin());Wire.failWrite=-1;
  Wire.failRead=0;assert(!es8311::begin());Wire.failRead=-1;
  Wire.failRead=0x31;assert(!es8311::mute(false));Wire.failRead=-1;
  Wire.failWrite=0x32;assert(!es8311::volume(29));Wire.failWrite=-1;
  assert(es8311::begin());
}
