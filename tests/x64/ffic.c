/* B72b: a real ffi source, so the scan passes and this case still tests the
   route's own rejection of extern C rather than the scan's file check. */
long long hs_add3(long long a, long long b, long long c) { return a + b + c; }
