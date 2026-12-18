/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef DELTASIM_TASK_WIRE_H
#define DELTASIM_TASK_WIRE_H

#include "ns3/packet.h"
#include "ns3/ptr.h"
#include "ns3/socket.h"

#include <cstdint>
#include <deque>
#include <functional>
#include <vector>

namespace ns3
{
namespace deltasim
{

/**
 * \file
 * What the edge's TCP connections carry (ADR-0002, decision 6). One
 * persistent connection per (UE, host) pair carries any number of records:
 *
 *   task,   UE -> host: id (8 bytes), D_in (4), D_out (4), then D_in bytes;
 *   result, host -> UE: id (8 bytes), D_out (4), then D_out bytes.
 *
 * Integers are big-endian. The bodies are zeros: only their size matters.
 */

/// Bytes of the header in front of every task.
constexpr uint32_t TASK_HEADER_BYTES = 16;
/// Bytes of the header in front of every result.
constexpr uint32_t RESULT_HEADER_BYTES = 12;

/// The header of a task.
struct TaskHeader
{
    uint64_t id;
    uint32_t dIn;
    uint32_t dOut;

    std::vector<uint8_t> Serialize() const;
    static TaskHeader Parse(const std::vector<uint8_t>& bytes);
};

/// The header of a result.
struct ResultHeader
{
    uint64_t id;
    uint32_t dOut;

    std::vector<uint8_t> Serialize() const;
    static ResultHeader Parse(const std::vector<uint8_t>& bytes);
};

/**
 * \brief Bytes waiting to enter a TCP socket.
 *
 * A socket takes only as many bytes as its send buffer has room for; the
 * rest waits here until the socket's send callback calls Drain again.
 */
class SendQueue
{
  public:
    /// Queue a packet's bytes after everything already queued.
    void Push(Ptr<Packet> p);
    /// Give the socket as many queued bytes as it takes now.
    void Drain(Ptr<Socket> socket);
    /// Bytes still waiting.
    uint64_t Pending() const;

  private:
    std::deque<Ptr<Packet>> m_chunks;
};

/**
 * \brief Splits a TCP byte stream into [header][body] records.
 *
 * The body's length is the 32-bit integer at \p lengthAt in the header.
 * TCP may cut the stream anywhere, so a record can span many reads and a
 * read can hold the end of one record and the start of the next.
 */
class RecordParser
{
  public:
    using Done = std::function<void(const std::vector<uint8_t>& header)>;

    RecordParser(uint32_t headerBytes, uint32_t lengthAt);

    /// Consume a packet; call \p done once per record whose last byte it holds.
    void Feed(Ptr<Packet> p, const Done& done);

  private:
    std::vector<uint8_t> m_header;
    uint32_t m_lengthAt;
    uint32_t m_got = 0;   // header bytes received so far
    uint32_t m_left = 0;  // body bytes still to come
};

} // namespace deltasim
} // namespace ns3

#endif // DELTASIM_TASK_WIRE_H
