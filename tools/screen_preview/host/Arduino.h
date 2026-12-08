#pragma once
#include "pgmspace.h"
#include <algorithm>
#include <cctype>
#include <climits>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <ctime>
#include <string>
using std::max;
using std::min;
template<class T> inline T constrain(T n,T lo,T hi) {return std::clamp(n,lo,hi);}
using boolean = bool;
using byte = uint8_t;
using word = uint16_t;
constexpr double PI=3.141592653589793;
constexpr int LOW=0,HIGH=1,INPUT=0,OUTPUT=1,MSBFIRST=1;
inline void delay(unsigned long) {}
inline void delayMicroseconds(unsigned) {}
inline void yield() {}
inline void pinMode(int, int) {}
inline void digitalWrite(int, int) {}
inline int digitalRead(int) {return 0;}
inline uint32_t digitalPinToBitMask(int) {return 0;}
inline long random(long upper) {return std::rand()%upper;}
inline unsigned long millis() {return 123450;}
#ifndef _WIN32
inline char *ltoa(long n, char *buf, int) { sprintf(buf, "%ld", n); return buf; }
#endif

class String: public std::string {
 public:
  using std::string::string;
  String(const std::string &s): std::string(s) {}
  explicit String(int n): std::string(std::to_string(n)) {}
  int indexOf(char c,size_t from=0) const {return static_cast<int>(find(c,from));}
  int indexOf(const char *s,size_t from=0) const {return static_cast<int>(find(s,from));}
  String substring(size_t begin,size_t end=npos) const {return substr(begin,end-begin);}
  void remove(size_t begin,size_t n=npos) {erase(begin,n);}
  void replace(const String &needle,const String &replacement) {
    for(size_t i=0; (i=find(needle,i))!=npos; i+=replacement.size())
      std::string::replace(i,needle.size(),replacement);
  }
  void trim() {
    erase(0, find_first_not_of(" \r\t\n"));
    erase(find_last_not_of(" \r\t\n")+1);
  }
  bool endsWith(const String &tail) const {return size()>=tail.size() && compare(size()-tail.size(),tail.size(),tail)==0;}
  bool startsWith(const String &head) const {return compare(0,head.size(),head)==0;}
  void toLowerCase() {for(auto &c:*this)c=std::tolower((unsigned char)c);}
  void toUpperCase() {for(auto &c:*this)c=std::toupper((unsigned char)c);}
  void toCharArray(char *out,size_t len) const {if(len)std::snprintf(out,len,"%s",c_str());}
};
struct HostSerial {
  explicit operator bool() const {return false;}
  template<class... T> void print(T&&...) {}
  template<class... T> void println(T&&...) {}
  template<class... T> void printf(T&&...) {}
};
inline HostSerial Serial;
inline String operator+(const std::string &s, int number) {return s+std::to_string(number);}
