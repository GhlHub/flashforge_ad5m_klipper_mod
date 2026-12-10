// Test-only virtual GPIO for the native Linux MCU. Never opens a GPIO device.
#include <fcntl.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <unistd.h>
#include "command.h"
#include "gpio.h"
#include "sched.h"

DECL_ENUMERATION_RANGE("pin", "gpio0", 0, 16);

struct gpio_line {
    uint8_t value;
};

static struct gpio_line private_pins[16];
static struct gpio_line *pins = private_pins;

void
test_gpio_init(void)
{
    const char *path = getenv("KLIPPER_TEST_GPIO_FILE");
    if (!path)
        return;
    int fd = open(path, O_RDWR);
    if (fd < 0)
        exit(1);
    void *mapped = mmap(NULL, sizeof(private_pins), PROT_READ | PROT_WRITE,
                        MAP_SHARED, fd, 0);
    close(fd);
    if (mapped == MAP_FAILED)
        exit(1);
    pins = mapped;
}
DECL_INIT(test_gpio_init);

struct gpio_out
gpio_out_setup(uint32_t pin, uint8_t value)
{
    if (pin >= 16)
        shutdown("Invalid test GPIO");
    pins[pin].value = value;
    return (struct gpio_out){.line = &pins[pin]};
}

void
gpio_out_write(struct gpio_out gpio, uint8_t value)
{
    gpio.line->value = value;
}

void
gpio_out_reset(struct gpio_out gpio, uint8_t value)
{
    gpio_out_write(gpio, value);
}

void
gpio_out_toggle_noirq(struct gpio_out gpio)
{
    gpio.line->value ^= 1;
}

void
gpio_out_toggle(struct gpio_out gpio)
{
    gpio_out_toggle_noirq(gpio);
}

struct gpio_in
gpio_in_setup(uint32_t pin, int8_t pull_up)
{
    if (pin >= 16)
        shutdown("Invalid test GPIO");
    return (struct gpio_in){.line = &pins[pin]};
}

void
gpio_in_reset(struct gpio_in gpio, int8_t pull_up)
{
}

uint8_t
gpio_in_read(struct gpio_in gpio)
{
    return gpio.line->value;
}
