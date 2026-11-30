#include <array>
#include <cstdint>
#include <cstdio>
#include <string_view>

#include "Vtb_mac_reuse.h"

using Word = std::array<int, 32>;
using Bank = std::array<Word, 3>;

static void pack(VlWide<8>& bus, const Word& word) {
    for (unsigned i = 0; i < 8; ++i) bus[i] = 0;
    for (unsigned i = 0; i < word.size(); ++i)
        bus[i / 4] |= uint32_t(uint8_t(word[i])) << (8 * (i % 4));
}

static uint32_t dot(const Bank& activations, const Bank& weights, unsigned count) {
    int64_t sum = 0;
    for (unsigned row = 0; row < count; ++row)
        for (unsigned lane = 0; lane < 32; ++lane)
            sum += activations[row][lane] * weights[row][lane];
    return uint32_t(sum);
}

int main(int argc, char** argv) {
    const bool repeat_bank = argc == 2 && std::string_view(argv[1]) == "--repeat-bank";
    Vtb_mac_reuse dut;
    auto tick = [&] {
        dut.clk = 0;
        dut.eval();
        dut.clk = 1;
        dut.eval();
    };
    dut.ce = 0;
    dut.prior_a = dut.prior_b = 0;
    dut.rst_n = 0;
    tick();
    dut.rst_n = 1;
    Bank activations{}, bank_a{}, bank_b{};
    for (int row = 0; row < 3; ++row) {
        for (int lane = 0; lane < 32; ++lane) {
            activations[row][lane] = (17 * lane + 29 * row) % 256 - 128;
            bank_a[row][lane] = (11 * lane + 73 * row) % 256 - 128;
            bank_b[row][lane] = (31 * lane + 19 * row) % 256 - 128;
        }
    }
    dut.ce = 1;
    for (unsigned row = 0; row < activations.size(); ++row) {
        pack(dut.activation, activations[row]);
        pack(dut.weight_a, bank_a[row]);
        pack(dut.weight_b, repeat_bank ? bank_a[row] : bank_b[row]);
        tick();
        const uint32_t a = dot(activations, bank_a, row + 1);
        const uint32_t b = dot(activations, bank_b, row + 1);
        if (dut.result_a != a || dut.result_b != b) {
            std::fprintf(stderr, "MAC_REUSE mismatch after word %u: A=%08x expected=%08x B=%08x expected=%08x\n",
                         row, dut.result_a, a, dut.result_b, b);
            return 1;
        }
        dut.prior_a = dut.result_a;
        dut.prior_b = dut.result_b;
    }
    dut.final();
    std::puts("MAC_REUSE PASS: two banks, three 32-lane words each");
}
