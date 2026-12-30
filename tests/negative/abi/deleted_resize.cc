// expected-error: no member named 'resize'
#include <zerolog/abi/contract.hpp>
int main() {
  zerolog::InplaceVector<int, 2> v;
  v.resize(1);
}
