import asyncio

import httpx
import pytest

from wingman.cluster import Certificate, Cluster, Election
from wingman.persistence.journal import Journal
from wingman.config import NetworkConfig
from support import config_for


class Network:
    def __init__(self, tmp_path, count=3, fallback_node=None):
        self.nodes = {}
        self.links = set()
        self.now = 100
        self.recipients = {}
        members = []
        for index in range(count):
            name = f'node-{index}'
            member = dict(node_id=name, host_name=name, url=f'http://{name}')
            self.recipients[name] = name
            if name == fallback_node:
                member['fallback_url'] = f'http://{name}-alternate'
                self.recipients[f'{name}-alternate'] = name
            members.append(member)
        for member in members:
            name = member['node_id']
            config = config_for(tmp_path / name, node_id=name, port=80, nodes=members)
            async def handle(request, source=name):
                destination = request.url.host
                if (source, destination) not in self.links:
                    raise httpx.ConnectError('partition')
                node = self.nodes[self.recipients[destination]]
                import json
                if request.url.path == '/cluster/hello':
                    value = node.announcement()
                elif request.url.path == '/cluster/vote':
                    value = node.vote(Election(**json.loads(request.content)))
                else:
                    value = node.commit(Certificate(**json.loads(request.content)))
                return httpx.Response(200, json=value)
            self.nodes[name] = Cluster(config, Journal(config.database),
                client=httpx.AsyncClient(transport=httpx.MockTransport(handle)), clock=lambda: self.now)
        self.connect([list(self.nodes)])

    def connect(self, groups):
        self.links = {(source, endpoint) for group in groups for source in group
                      for endpoint, target in self.recipients.items() if target in group and target != source}

    async def settle(self, turns=6):
        for _ in range(turns):
            await asyncio.gather(*(node.tick() for node in self.nodes.values()))
            self.now += .1

    async def close(self):
        for node in self.nodes.values():
            await node.close()
            node.journal.close()


@pytest.mark.asyncio
async def test_elect_partition_and_rejoin(tmp_path):
    network = Network(tmp_path)
    try:
        await network.settle()
        assert {node.leader_id for node in network.nodes.values()} == {'node-0'}
        assert all(len(node.members) == 3 for node in network.nodes.values())
        network.connect([['node-0'], ['node-1', 'node-2']])
        await network.settle()
        assert network.nodes['node-0'].is_leader
        assert network.nodes['node-1'].is_leader
        assert network.nodes['node-2'].leader_id == 'node-1'
        network.connect([list(network.nodes)])
        await network.settle()
        assert {node.leader_id for node in network.nodes.values()} == {'node-0'}
        assert sum(node.is_leader for node in network.nodes.values()) == 1
    finally:
        await network.close()


@pytest.mark.asyncio
async def test_peer_failover_preserves_identity_and_recovers_primary(tmp_path):
    network = Network(tmp_path, fallback_node='node-1')
    try:
        await network.settle()
        first = network.nodes['node-0']
        assert first.direct['node-1']['url'] == 'http://node-1'
        primary = set(network.links)
        network.links = {link for link in primary if link[1] != 'node-1'}
        first.certificate = None
        await network.settle()
        assert {node.leader_id for node in network.nodes.values()} == {'node-0'}
        assert all(node.members == ('node-0', 'node-1', 'node-2') for node in network.nodes.values())
        assert first.direct['node-1']['url'] == 'http://node-1-alternate'
        assert network.nodes['node-1'].announcement()['url'] == 'http://node-1'

        network.recipients['node-1-alternate'] = 'node-2'
        await first.tick()
        assert 'node-1' not in first.direct

        network.recipients['node-1-alternate'] = 'node-1'
        network.links = primary
        await network.settle()
        assert first.direct['node-1']['url'] == 'http://node-1'
        assert {node.leader_id for node in network.nodes.values()} == {'node-0'}
    finally:
        await network.close()


def test_fallback_urls_are_validated_and_unique(tmp_path):
    from pydantic import ValidationError
    member = dict(node_id='node-a', host_name='node-a', url='http://127.0.0.1:57261')
    peer = dict(node_id='node-b', host_name='node-b', url='http://127.0.0.2:57261')
    for url in (member['url'] + '/', peer['url'], 'http://user@127.0.0.3:57261'):
        with pytest.raises(ValidationError):
            NetworkConfig(network_id='lan', task_url='http://127.0.0.1:57262',
                          nodes=[{**member, 'fallback_url': url}, peer])
    with pytest.raises(ValidationError, match='Listen port must match'):
        config_for(tmp_path, nodes=[{**member, 'fallback_url': 'http://127.0.0.2:57263'}])


@pytest.mark.asyncio
async def test_standalone_and_expired_leader(tmp_path):
    network = Network(tmp_path, count=1)
    try:
        await network.settle()
        node = network.nodes['node-0']
        assert node.is_leader
        assert node.status()['specs']['cpu_count'] >= 1
        network.now += node.config.leader_lease_seconds + 1
        assert node.leader_id is None
    finally:
        await network.close()


@pytest.mark.asyncio
async def test_votes_persist_and_invalid_certificates_are_rejected(tmp_path):
    config = config_for(tmp_path)
    node = Cluster(config, Journal(config.database))
    election = Election(network_id='default', members=['node-a'], candidate='node-a', term=5)
    try:
        assert node.vote(election)['granted']
        await node.close()
        node.journal.close()
        node = Cluster(config, Journal(config.database))
        assert node.journal.get('election_term') == 5
        assert node.journal.get('election_vote')['candidate'] == 'node-a'
        assert not node.vote(election.model_copy(update={'term': 4}))['granted']
        assert not node.commit(Certificate(**election.model_dump(), votes=[]))['accepted']
        assert node.commit(Certificate(**election.model_dump(), votes=['node-a']))['accepted']
        assert not node.vote(election.model_copy(update={'network_id': 'foreign'}))['granted']
    finally:
        await node.close()
        node.journal.close()


@pytest.mark.asyncio
async def test_asymmetric_reachability_cannot_certify_a_common_leader(tmp_path):
    network = Network(tmp_path, count=2)
    try:
        network.links = {('node-0', 'node-1')}
        await network.settle()
        assert not network.nodes['node-0'].is_leader
        assert network.nodes['node-1'].is_leader
    finally:
        await network.close()


def test_local_configuration_rejects_credential_urls_and_traversal_ids(tmp_path):
    from pydantic import ValidationError
    for changes in [{'node_id': '../x'}, {'task_url': 'http://user:pass@localhost'}, {'peers': ['file:///tmp/x']}]:
        with pytest.raises(ValidationError):
            config_for(tmp_path, **changes)


@pytest.mark.asyncio
async def test_configured_master_precedes_sort_order_and_disabled_peers_are_not_probed(tmp_path):
    network = Network(tmp_path)
    try:
        for node in network.nodes.values():
            node.config._network.master_node_id = 'node-2'
        await network.settle()
        assert {node.leader_id for node in network.nodes.values()} == {'node-2'}
        node = network.nodes['node-0']
        for member in node.config._network.nodes:
            if member.node_id != 'node-0':
                member.enabled = False
        assert node.config.peers == []
        await node.tick()
        assert node.is_leader
        from wingman.application.runtime import NodeRuntime, Unavailable
        runtime = NodeRuntime(node.config, node.journal, node)
        try:
            with pytest.raises(Unavailable, match='only on the configured Master'):
                await runtime.answer({})
        finally:
            await runtime.close()
    finally:
        await network.close()
