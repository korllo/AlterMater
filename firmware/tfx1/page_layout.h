#pragma once
#include <ArduinoJson.h>
#include <stdint.h>
#include <string.h>

namespace page_layout {
// IDs are stored as indices in NVS; preserve the order of this table.
constexpr uint8_t pageCount=7;
static const char *const names[pageCount]={"agent","clock","calendar","weather","market","todo","timer"};

inline int id(const char *name) {
  if(name) for(int i=0;i<pageCount;++i) if(!strcmp(name,names[i])) return i;
  return -1;
}
struct Order {
  uint8_t version=1, count=0, pages[pageCount]{};
  bool valid() const {
    if(version!=1 || !count || count>pageCount) return false;
    unsigned mask=0;
    for(int i=0;i<count;++i) {
      if(pages[i]>=pageCount || (mask&(1u<<pages[i]))) return false;
      mask|=1u<<pages[i];
    }
    return true;
  }
  int position(int page) const {
    for(int i=0;i<count;++i) if(pages[i]==page) return i;
    return -1;
  }
};

struct Navigation {
  Order order{};
  bool configured=false, dirty=false;
  uint8_t current=0;
  int lastRemote=-1;
  bool baseline=false;

  Navigation() {
    order.count=pageCount;
    for(int i=0;i<pageCount;++i) order.pages[i]=i;
  }
  const char *name() const {return names[current];}
  bool select(const char *requested) {
    int target=id(requested);
    if(order.position(target)<0) return false;
    current=target;
    return true;
  }
  bool advance() {
    if(order.count==1) return false;
    int i=order.position(current);
    current=order.pages[(i+1)%order.count];
    return true;
  }
  void restore(const Order &record) {
    if(!record.valid()) return;
    order=record;
    current=order.pages[0];
    configured=true;
    baseline=false;
    dirty=false;
  }
  void snapshot(JsonObjectConst pages) {
    if(pages.isNull()) return;
    Order proposed{};
    JsonArrayConst values=pages["display_order"];
    if(values.size() && values.size()<=pageCount) {
      for(JsonVariantConst entry:values) {
        int target=id(entry.as<const char *>());
        if(target<0) break;
        proposed.pages[proposed.count++]=target;
      }
    }
    bool valid=proposed.count==values.size() && proposed.valid();
    bool first=valid && !configured;
    if(valid && (first || memcmp(&proposed,&order,sizeof order))) {
      order=proposed;
      configured=true;
      dirty=true;
    }
    int remote=id(pages["current"] | "");
    bool removed=order.position(current)<0;
    // The first snapshot after a reboot acknowledges the server's last viewed
    // page without replacing the home screen. An explicit PAGE command wins.
    if(first || !configured || (!removed && baseline && remote!=lastRemote)) {
      if(order.position(remote)>=0) current=remote;
      else if(first || removed) current=order.pages[0];
    } else if(removed) current=order.pages[0];
    lastRemote=remote;
    baseline=true;
  }
};
} // namespace page_layout
