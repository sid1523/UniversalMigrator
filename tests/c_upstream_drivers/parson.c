#include <stdio.h>
#include <string.h>
#include "parson.h"
int main(void) {
  const char *t[] = {"{\"a\":{\"b\":[1,2.5,-3e2,true,false,null,\"x\\u00e9\\n\\\"\"]},\"n\":\"v\"}", "[]", "{}", "[1,2", "{\"a\":1,\"a\":2}", "\"\\ud83d\\ude00\"", "[1,]", "  [ 1 , [ [ ] ] ] ", "nul", "[0.1,1e400,123456789012]", "{\"k\":{\"k\":{\"k\":{}}}}", "\"\\x\""};
  for (int i = 0; i < 12; i++) { JSON_Value *v = json_parse_string(t[i]); if (!v) { printf("%d bad\n", i); continue; }
    char *s = json_serialize_to_string(v), *p = json_serialize_to_string_pretty(v); JSON_Value *w = json_parse_string(s ? s : "null"), *d = json_value_deep_copy(v);
    printf("%d %d %s\n%s\n%d %d %d\n", i, json_value_get_type(v), s ? s : "(null)", p ? p : "(null)", (int)json_serialization_size(v), json_value_equals(v, w), json_value_equals(v, d));
    json_free_serialized_string(s); json_free_serialized_string(p); json_value_free(v); json_value_free(w); json_value_free(d); }
  JSON_Value *r = json_value_init_object(); JSON_Object *o = json_value_get_object(r);
  json_object_dotset_string(o, "p.q.r", "deep"); json_object_dotset_number(o, "p.n", 4.25); json_object_set_boolean(o, "t", 1); json_object_set_null(o, "z");
  for (int i = 0; i < 40; i++) { char k[8]; snprintf(k, 8, "k%d", i); json_object_set_number(o, k, i * i); }
  for (int i = 0; i < 40; i += 3) { char k[8]; snprintf(k, 8, "k%d", i); json_object_remove(o, k); }
  char *s = json_serialize_to_string(r); printf("%s %s %g %d\n", s, json_object_dotget_string(o, "p.q.r"), json_object_dotget_number(o, "p.n"), (int)json_object_get_count(o)); json_free_serialized_string(s); json_value_free(r); return 0; }
