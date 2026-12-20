#pragma once
#include "observation.h"

namespace observation_cases {
const char* const id = "0123456789abcdef";
const std::string token = "g4r_" + std::string(64, 'b');
const std::string fields = R"({"mode":"manual_timed","command":"DRAIN","remaining_seconds":0,"state":"MANUAL_DRAIN","reason":"manual_idle","action":"TIMED_SHOWER","action_enabled":false})";

std::string frame(std::string base, const std::string& echo, unsigned age, unsigned budget) {
  base.pop_back();
  return base + ",\"request_id\":\"" + echo + "\",\"decision_age_ms\":" +
      std::to_string(age) + ",\"valid_for_ms\":" + std::to_string(budget) + "}";
}

void builder_and_correlation() {
  char request[512], generated[17];
  uint32_t word = 0xabcdef00;
  observation_request_id([&word]() { return word++; }, generated);
  TEST_ASSERT_EQUAL_STRING("abcdef00abcdef01", generated);
  TEST_ASSERT_TRUE(build_observation_request("fixture:80", token.c_str(), id, request, sizeof(request)));
  const std::string expected = "GET /api/v1/display/observation HTTP/1.0\r\nHost: fixture:80\r\n"
      "X-Gen4-Token: " + token + "\r\nX-Gen4-Request: " + id +
      "\r\nCache-Control: no-store\r\nAccept: application/json\r\nConnection: close\r\n\r\n";
  TEST_ASSERT_EQUAL_STRING(expected.c_str(), request);
  TEST_ASSERT_FALSE(build_observation_request("fixture:80", token.c_str(), id, request, expected.size()));
  TEST_ASSERT_EQUAL(0, request[0]);
  for (const char* host : {"fixture\r\nX: injected", "user@fixture", "fixture/path", "a:65536"})
    TEST_ASSERT_FALSE(build_observation_request(host, token.c_str(), id, request, sizeof(request)));
  for (const auto& bad : {token.substr(0, 67), token + "a", "g4r_" + std::string(64, 'A'),
                          std::string("legacy-display")})
    TEST_ASSERT_FALSE(build_observation_request("fixture", bad.c_str(), id, request, sizeof(request)));
  for (const char* bad : {"0123456789abcdeF", "0123456789abcde", "0123456789abcdef0"})
    TEST_ASSERT_FALSE(build_observation_request("fixture", token.c_str(), bad, request, sizeof(request)));
}

void strict_schema_and_budget() {
  const auto good = frame(fields, id, 44998, 2);
  Status status;
  TEST_ASSERT_TRUE(parse_observation(good.data(), good.size(), id, status));
  TEST_ASSERT_FALSE(status.may_start);
  TEST_ASSERT_TRUE(observation_fresh(status, UINT32_MAX, 0));
  TEST_ASSERT_FALSE(observation_fresh(status, UINT32_MAX, 1));
  TEST_ASSERT_FALSE(observation_fresh(status, 1, 0));
  const auto rejects = [&](const std::string& json) {
    TEST_ASSERT_FALSE(parse_observation(json.data(), json.size(), id, status));
    TEST_ASSERT_FALSE(observation_fresh(status, 0, 0));
    TEST_ASSERT_EQUAL_INT(int(Command::Unknown), int(status.command));
  };
  for (auto bad : {fields, good + "{}", good + std::string(1, '\0'),
                   frame(fields, "1123456789abcdef", 0, 5000), frame(fields, id, 45000, 1),
                   frame(fields, id, 44999, 2), frame(fields, id, 0, 5001), frame(fields, id, 0, 0)})
    rejects(bad);
  const char* substitutions[][2] = {
    {"false", "true"}, {"false", "\"false\""}, {"44998", "2.0"}, {"44998", "-1"},
    {"44998", "01"}, {"44998", "1e2"}, {"44998", "\"0\""}, {"44998", "4294967296"},
    {"manual_idle", "manual\\u0000idle"}, {"manual_idle", "\\ud800idle"},
    {"manual_idle", "\xc0\x80"}, {"MANUAL_DRAIN", "FAULT"},
    {"\"reason\"", "\"extra\""}, {"\"reason\"", "\"state\""},
    {"\"reason\":\"manual_idle\",", ""}, {"\"reason\"", "\"reason\":\"first\",\"reason\""},
    {"\"manual_idle\"", "2"}, {"manual_timed", "unknown"}, {"DRAIN\"", "MIXED\""},
    {"MANUAL_DRAIN", "UNKNOWN"}, {"MANUAL_DRAIN", "NORMAL"},
    {"manual_timed", "safe_drain"}, {"DRAIN\"", "SUPPLY\""},
    {"TIMED_SHOWER", "OTHER"}, {"seconds\":0", "seconds\":1"},
  };
  for (const auto& pair : substitutions) {
    std::string bad = good;
    rejects(bad.replace(bad.find(pair[0]), std::strlen(pair[0]), pair[1]));
  }
  const std::string timed = R"({"mode":"manual_timed","command":"SUPPLY","remaining_seconds":1,"state":"TIMED_SHOWER","reason":"timer","action":"CLOSE_NOW","action_enabled":false})";
  const auto short_timer = frame(timed, id, 0, 7);
  TEST_ASSERT_TRUE(parse_observation(short_timer.data(), short_timer.size(), id, status));
  Model model;
  TEST_ASSERT_TRUE(model.accept(status, true, 100, 0));
  TEST_ASSERT_TRUE(model.fresh(106));
  TEST_ASSERT_FALSE(model.fresh(107));
  rejects(frame(timed, id, 0, 1001));
  rejects(frame(std::string(timed).replace(timed.find("TIMED_SHOWER"), 12, "MANUAL_DRAIN"), id, 0, 7));
  rejects(frame(std::string(timed).replace(timed.find("manual_timed"), 12, "safe_drain"), id, 0, 7));
  for (const char* json : {
      R"({"mode":"automatic","command":"SUPPLY","remaining_seconds":0,"state":"NORMAL","reason":"automatic_normal","action":"TIMED_SHOWER","action_enabled":false})",
      R"({"mode":"weather_assisted","command":"SUPPLY","remaining_seconds":0,"state":"AUTO_SUPPLY","reason":"weather","action":"TIMED_SHOWER","action_enabled":false})"}) {
    const auto full = frame(json, id, 20, 5000);
    TEST_ASSERT_TRUE(parse_observation(full.data(), full.size(), id, status));
    TEST_ASSERT_FALSE(status.may_start);
  }
  rejects(frame(std::string(timed).replace(timed.find("seconds\":1"), 10, "seconds\":0"), id, 0, 1));
}

void response_requires_json_length_and_no_store() {
  for (const std::string headers : {"Content-Type: application/json\r\n",
       "Cache-Control: no-store\r\n",
       "Content-Type: text/plain\r\nCache-Control: no-store\r\n",
       "Content-Type: application/json\r\nCache-Control: max-age=10\r\n",
       "Content-Type: application/json\r\nCache-Control: no-store\r\nCache-Control: no-store\r\n"}) {
    FakeSocket socket;
    socket.response = "HTTP/1.0 200 OK\r\n" + headers + "Content-Length: 2\r\n\r\n{}";
    char body[16];
    size_t length;
    uint32_t started;
    TEST_ASSERT_FALSE(http_exchange(socket, "GET / HTTP/1.0\r\n\r\n", body, sizeof(body),
                                    length, started, true));
    TEST_ASSERT_EQUAL(0, length);
  }
}
}  // namespace observation_cases
