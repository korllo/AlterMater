// c++ -std=c++11 firmware/tests/ota_receipt_test.cpp -o ota_receipt_test
#include "../tfx1/ota_receipt.h"
#include <assert.h>
#include <string>
#include <vector>
#include <cstdio>

static const std::string id="11111111-2222-4eee-8abc-1234567890ab";
static const char target[]="tfx1-0.4.2", previous[]="tfx1-0.4.1";
struct Server {
  bool available=true,ackStorage=true,receiptStorage=true;
  std::string ack,record=std::string(target)+"#"+id;
  std::vector<std::string> calls;
  unsigned deliveries=0,accepted=0;
  bool flush(const char *version) {
    device_ota::Receipt r{};
    if(!device_ota::read(record.c_str(),version,r)) return false;
    return device_ota::finish(r,[&](const device_ota::Receipt &event) {
      calls.push_back("post"); ++deliveries;
      assert(event.id==id && !strcmp(event.version,target));
      if(!available) return false;
      ++accepted;return true;
    },[&](const char *value) {
      calls.push_back("ack");
      if(!ackStorage) return false;
      ack=value;return true;
    },[&]() {
      calls.push_back("clear");
      if(!receiptStorage) return false;
      record.clear();return true;
    });
  }
};
static void bootReceipt() {
  device_ota::Receipt r{};
  std::string old=std::string(target)+"#"+id;
  assert(device_ota::read(old.c_str(),target,r) && r.code==0 && r.id==id);
  assert(device_ota::read(old.c_str(),previous,r) && r.code==device_ota::Interrupted);
  for(int code=3;code<=9;++code) {
    auto failure=old+"#"+std::to_string(code);
    assert(device_ota::read(failure.c_str(),target,r) && r.code==code);
    assert(device_ota::read(failure.c_str(),previous,r) && r.code==code);
  }
  assert(!device_ota::read((std::string(target)+"#").c_str(),target,r));
  assert(!device_ota::read((old+"#0").c_str(),target,r));
  assert(!device_ota::read((old+"#93").c_str(),target,r));
  assert(!device_ota::read((old+"x3").c_str(),target,r));
  assert(!device_ota::read(("unknown#"+id+"#3").c_str(),target,r));
  assert(!device_ota::read(("#"+id).c_str(),target,r));
  assert(device_ota::read(("#"+id+"#3").c_str(),target,r) && !*r.version && r.code==3);
}
static void terminalOrdering() {
  Server s; s.available=false;
  assert(!s.flush(target) && s.ack.empty() && !s.record.empty());
  assert(s.calls==std::vector<std::string>{"post"});
  s.available=true;s.ackStorage=false;s.calls.clear();
  assert(!s.flush(target) && s.ack.empty() && !s.record.empty());
  assert((s.calls==std::vector<std::string>{"post","ack"}));
  s.ackStorage=true;s.receiptStorage=false;s.calls.clear();
  assert(!s.flush(target) && s.ack==id && !s.record.empty());
  s.receiptStorage=true;s.calls.clear();assert(s.flush(target));
  assert((s.calls==std::vector<std::string>{"post","ack","clear"}));
  assert(s.record.empty() && s.ack==id && !s.flush(target));
  s.record=std::string(target)+"#"+id+"#7";s.ack="";
  assert(s.flush(previous) && s.ack==id && s.record.empty());
}
int main() {
  bootReceipt();terminalOrdering();
  puts("OTA 0.4.1 receipt, rollover, correlated failures and durable ACK ordering passed.");
}
