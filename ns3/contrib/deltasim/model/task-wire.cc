/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "task-wire.h"

#include "ns3/abort.h"

#include <algorithm>
#include <cstring>

namespace ns3
{
namespace deltasim
{

namespace
{

void
PutU64(std::vector<uint8_t>& b, size_t at, uint64_t v)
{
    for (int i = 7; i >= 0; --i, v >>= 8)
    {
        b[at + i] = static_cast<uint8_t>(v & 0xff);
    }
}

void
PutU32(std::vector<uint8_t>& b, size_t at, uint32_t v)
{
    for (int i = 3; i >= 0; --i, v >>= 8)
    {
        b[at + i] = static_cast<uint8_t>(v & 0xff);
    }
}

uint64_t
GetU64(const std::vector<uint8_t>& b, size_t at)
{
    uint64_t v = 0;
    for (int i = 0; i < 8; ++i)
    {
        v = (v << 8) | b[at + i];
    }
    return v;
}

uint32_t
GetU32(const std::vector<uint8_t>& b, size_t at)
{
    uint32_t v = 0;
    for (int i = 0; i < 4; ++i)
    {
        v = (v << 8) | b[at + i];
    }
    return v;
}

} // namespace

std::vector<uint8_t>
TaskHeader::Serialize() const
{
    std::vector<uint8_t> b(TASK_HEADER_BYTES);
    PutU64(b, 0, id);
    PutU32(b, 8, dIn);
    PutU32(b, 12, dOut);
    return b;
}

TaskHeader
TaskHeader::Parse(const std::vector<uint8_t>& b)
{
    NS_ABORT_MSG_IF(b.size() != TASK_HEADER_BYTES, "TaskHeader: wrong size " << b.size());
    return {GetU64(b, 0), GetU32(b, 8), GetU32(b, 12)};
}

std::vector<uint8_t>
ResultHeader::Serialize() const
{
    std::vector<uint8_t> b(RESULT_HEADER_BYTES);
    PutU64(b, 0, id);
    PutU32(b, 8, dOut);
    return b;
}

ResultHeader
ResultHeader::Parse(const std::vector<uint8_t>& b)
{
    NS_ABORT_MSG_IF(b.size() != RESULT_HEADER_BYTES, "ResultHeader: wrong size " << b.size());
    return {GetU64(b, 0), GetU32(b, 8)};
}

void
SendQueue::Push(Ptr<Packet> p)
{
    if (p->GetSize() > 0)
    {
        m_chunks.push_back(p);
    }
}

void
SendQueue::Drain(Ptr<Socket> socket)
{
    while (!m_chunks.empty())
    {
        const uint32_t room = socket->GetTxAvailable();
        if (room == 0)
        {
            return; // the socket's send callback calls Drain again
        }
        Ptr<Packet> p = m_chunks.front();
        if (p->GetSize() <= room)
        {
            NS_ABORT_MSG_IF(socket->Send(p) < 0, "SendQueue: TCP Send failed");
            m_chunks.pop_front();
        }
        else
        {
            NS_ABORT_MSG_IF(socket->Send(p->CreateFragment(0, room)) < 0,
                            "SendQueue: TCP Send failed");
            m_chunks.front() = p->CreateFragment(room, p->GetSize() - room);
        }
    }
}

uint64_t
SendQueue::Pending() const
{
    uint64_t n = 0;
    for (const Ptr<Packet>& p : m_chunks)
    {
        n += p->GetSize();
    }
    return n;
}

RecordParser::RecordParser(uint32_t headerBytes, uint32_t lengthAt)
    : m_header(headerBytes),
      m_lengthAt(lengthAt)
{
    NS_ABORT_MSG_IF(lengthAt + 4 > headerBytes, "RecordParser: length field outside the header");
}

void
RecordParser::Feed(Ptr<Packet> p, const Done& done)
{
    const uint32_t size = p->GetSize();
    std::vector<uint8_t> buf(size);
    p->CopyData(buf.data(), size);
    uint32_t i = 0;
    while (i < size)
    {
        if (m_got < m_header.size())
        {
            const uint32_t n =
                std::min<uint32_t>(static_cast<uint32_t>(m_header.size()) - m_got, size - i);
            std::memcpy(m_header.data() + m_got, buf.data() + i, n);
            m_got += n;
            i += n;
            if (m_got < m_header.size())
            {
                continue;
            }
            m_left = GetU32(m_header, m_lengthAt);
        }
        else
        {
            const uint32_t n = std::min<uint32_t>(m_left, size - i);
            m_left -= n;
            i += n;
        }
        if (m_got == m_header.size() && m_left == 0)
        {
            const std::vector<uint8_t> header = m_header;
            m_got = 0;
            done(header);
        }
    }
}

} // namespace deltasim
} // namespace ns3
