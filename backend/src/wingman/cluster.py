"""Availability-first elections within mutually reachable membership views.

This is intentionally not a replicated consensus log: minority partitions elect
leaders too. Votes and terms fence leaders only within their membership view.
"""
import asyncio
import hashlib
import json
import os
import platform
import shutil
import subprocess
import time

import httpx
from pydantic import BaseModel, ConfigDict, Field

from wingman.persistence.journal import Journal
from wingman.config import NodeConfig


def hardware(workspace):
    workspace.mkdir(parents=True, exist_ok=True)
    memory = None
    try:
        memory = os.sysconf('SC_PHYS_PAGES') * os.sysconf('SC_PAGE_SIZE')
    except (ValueError, OSError):
        if platform.system() == 'Darwin':
            memory = int(subprocess.check_output(['sysctl', '-n', 'hw.memsize'], text=True))
    return {'os': platform.system(), 'architecture': platform.machine(), 'cpu_count': os.cpu_count(),
            'memory_bytes': memory, 'disk_free_bytes': shutil.disk_usage(workspace).free}


class Election(BaseModel):
    model_config = ConfigDict(extra='forbid')
    network_id: str
    members: list[str] = Field(min_length=1, max_length=101)
    candidate: str
    term: int = Field(ge=1)


class Certificate(Election):
    votes: list[str]


class Cluster:
    def __init__(self, config: NodeConfig, journal: Journal, client=None, clock=time.monotonic):
        self.config, self.journal, self.clock = config, journal, clock
        self.client = client or httpx.AsyncClient(timeout=config.request_timeout, trust_env=False)
        self.specs = hardware(config.workspace)
        self.direct = {}
        self.members = (config.node_id,)
        self.reciprocal = not config.peers
        self.certificate = None
        self.leader_until = 0
        self.term = journal.get('election_term', 0)
        self.voted = journal.get('election_vote')
        self.last_error = None
        self.ticks = 0

    @property
    def leader_id(self):
        if (self.certificate and self.clock() < self.leader_until
                and tuple(self.certificate.members) == self.members and self.reciprocal):
            return self.certificate.candidate
        return None

    @property
    def is_leader(self):
        return self.leader_id == self.config.node_id

    @property
    def view(self):
        return hashlib.sha256(json.dumps([self.config.network_id, self.members]).encode()).hexdigest()

    def announcement(self):
        return {'node_id': self.config.node_id, 'host_name': self.config.host_name,
                'network_id': self.config.network_id, 'url': self.config.advertise_url,
                'specs': self.specs, 'capacity': self.config.capacity,
                'reachable': sorted([self.config.node_id, *self.direct]),
                'term': self.term, 'leader_id': self.leader_id, 'view': self.view}

    def status(self):
        return {**self.announcement(), 'role': 'leader' if self.is_leader else 'follower',
                'members': list(self.members), 'nodes': [self.announcement(), *self.direct.values()],
                'certificate': self.certificate.model_dump() if self.leader_id else None,
                'error': self.last_error, 'ticks': self.ticks}

    def eligible(self, election):
        return (self.reciprocal and election.network_id == self.config.network_id
                and tuple(election.members) == self.members
                and election.candidate == self.candidate)

    @property
    def candidate(self):
        return self.config.master_node_id if self.config.master_node_id in self.members else min(self.members)

    def vote(self, election: Election):
        if not self.eligible(election) or election.term < self.term:
            return {'granted': False, 'term': self.term, 'node_id': self.config.node_id}
        desired = {'view': self.view, 'candidate': election.candidate, 'term': election.term}
        if election.term == self.term and self.voted and self.voted != desired:
            return {'granted': False, 'term': self.term, 'node_id': self.config.node_id}
        self.term, self.voted = election.term, desired
        # Store term and vote in one SQLite transaction across process restarts.
        self.journal.db.execute('begin immediate')
        try:
            self.journal.set('election_term', self.term)
            self.journal.set('election_vote', desired)
            self.journal.db.execute('commit')
        except BaseException:
            self.journal.db.execute('rollback')
            raise
        self.certificate = None
        self.leader_until = 0
        return {'granted': True, 'term': self.term, 'node_id': self.config.node_id}

    def commit(self, certificate: Certificate):
        desired = {'view': self.view, 'candidate': certificate.candidate, 'term': certificate.term}
        if (not self.eligible(certificate) or sorted(certificate.votes) != list(self.members)
                or certificate.term != self.term or self.voted != desired):
            return {'accepted': False}
        self.certificate = certificate
        self.leader_until = self.clock() + self.config.leader_lease_seconds
        return {'accepted': True}

    async def send(self, url, method, path, value=None):
        response = await self.client.request(method, url + path, json=value,
                                             timeout=self.config.request_timeout)
        response.raise_for_status()
        return response.json()

    async def tick(self):
        config = self.config
        async def probe(url):
            try:
                value = await self.send(url, 'GET', '/cluster/hello')
                expected = next(node for node in config._network.nodes if node.url == url)
                if (value['network_id'] != config.network_id or value['node_id'] != expected.node_id
                        or value['host_name'] != expected.host_name or NodeConfig.url(value['url']) != url):
                    return None
                return value
            except (httpx.HTTPError, ValueError, KeyError, TypeError):
                return None
        results = await asyncio.gather(*(probe(url) for url in config.peers if url != config.advertise_url))
        direct = {}
        for value in results:
            if value:
                if value['node_id'] in direct:
                    raise ValueError('Duplicate node identity in configured peers')
                direct[value['node_id']] = value
        members = tuple(sorted([config.node_id, *direct]))
        self.direct = direct
        self.reciprocal = all(set(members) <= set(value['reachable']) for value in direct.values())
        if members != self.members or not self.reciprocal:
            self.certificate, self.leader_until = None, 0
        self.members = members
        self.ticks += 1
        if not self.reciprocal or config.node_id != self.candidate:
            return
        certificate = self.certificate if self.is_leader else None
        if certificate is None:
            election = Election(network_id=config.network_id, members=list(members), candidate=config.node_id,
                                term=max([self.term, *[value['term'] for value in direct.values()]]) + 1)
            own_vote = self.vote(election)
            async def request_vote(node):
                try:
                    return await self.send(node['url'], 'POST', '/cluster/vote', election.model_dump())
                except (httpx.HTTPError, ValueError):
                    return {'granted': False}
            votes = [own_vote, *await asyncio.gather(*(request_vote(node) for node in direct.values()))]
            if not all(vote.get('granted') and vote.get('term') == election.term for vote in votes):
                return
            certificate = Certificate(**election.model_dump(), votes=sorted(vote['node_id'] for vote in votes))
        async def announce(node):
            try:
                value = await self.send(node['url'], 'POST', '/cluster/heartbeat', certificate.model_dump())
                return value.get('accepted', False)
            except (httpx.HTTPError, ValueError):
                return False
        accepted = await asyncio.gather(*(announce(node) for node in direct.values()))
        if all(accepted):
            self.commit(certificate)
        else:
            self.certificate, self.leader_until = None, 0

    async def run(self):
        while True:
            try:
                await self.tick()
                self.last_error = None
            except Exception as exc:
                self.last_error = str(exc)
                self.certificate, self.leader_until = None, 0
            await asyncio.sleep(self.config.heartbeat_seconds)

    async def close(self):
        await self.client.aclose()
