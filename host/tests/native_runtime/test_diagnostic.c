/* No fake hardware API is linked: diagnostic code must need none. */
#include "etp_capture_runtime.h"
int main(void)
{
    etp_capture_runtime();
    return 0;
}
