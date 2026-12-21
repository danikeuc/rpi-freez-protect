#pragma once
#include "managed_display.h"
#include <cstdlib>
#include <cstring>
#include <string>

// The Manager is simulated. The socket adapter always connects to loopback.
template<class Socket>
struct ManagedLocal : gen4::ManagedIo {
  Socket& socket;
  int expected_port;
  uint64_t id;
  int profiles=0, calls=0, reports=0;
  bool bad=false;
  ManagedLocal(Socket& local, int port, const char* seed):socket(local),expected_port(port),id(std::strtoull(seed,nullptr,16)) {}
  uint32_t now() const override { return socket.now(); }
  bool live() const override { return true; }
  uint32_t random_word() override {
    auto part=uint32_t(id>>32); id <<= 32; return part;
  }
  bool exchange(gen4::Destination dest,const char* host,uint16_t port,const char* req,
                char* body,size_t cap,size_t& len) override {
    const std::string line(req);
    if(dest == gen4::Destination::HubTls && std::string(host)=="10.0.0.2" &&
         port==expected_port && line.find("GET /api/v1/display/observation HTTP/1.0\r\n")==0){
      ++calls;
      uint32_t start=0;
      return gen4::http_exchange(socket,req,body,cap,len,start,true);
    }
    const char* reply=nullptr;
    if(dest == gen4::Destination::ManagerTls && std::string(host)=="10.0.0.1" && port==8443){
      if(line.find("GET /v1/devices/self/profile HTTP/1.0\r\n")==0){
        ++profiles;
        reply=R"({"schema_version":1,"revision":7,"lease_seconds":120,"room":"Fixture","features":["freeze"],"action_features":[],"roon_zone_id":null,"blocked":{}})";
      }else if(line.find("POST /v1/devices/self/capabilities HTTP/1.0\r\n")==0 &&
               line.find("\"feature\":\"freeze\"")!=std::string::npos){
        ++reports;
        reply="{}";
      }
    }
    if(!reply || std::strlen(reply)>=cap){bad=true;return false;}
    len=std::strlen(reply);std::memcpy(body,reply,len+1);return true;
  }
};
