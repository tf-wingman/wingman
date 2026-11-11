import asyncio

import httpx
import pytest

from wingman.cluster import Certificate, Cluster, Election
from wingman.journal import Journal
from wingman.node_config import NodeConfig


class Network:
    def __init__(self, tmp_path, count=3):
        self.nodes = {}
        self.links = set()
        self.now = 100
        for index in range(count):
            name = f'node-{index}'
            config = NodeConfig(node_id=name, host_name=name, root=tmp_path / name,
                                workspace=tmp_path / name / 'workspace', advertise_url=f'http://{name}',
                                peers=[f'http://node-{n}' for n in range(count) if n != index])
            async def handle(request, source=name):
                destination = request.url.host
                if (source, destination) not in self.links:
                    raise httpx.ConnectError('partition')
                node = self.nodes[destination]
                import json
                if request.url.path == '/cluster/hello':
                    value = node.announcement()
                elif request.url.path == '/cluster/vote':
                    value = node.vote(Election(**json.loads(request.content)))
                else:
                    value = node.commit(Certificate(**json.loads(request.content)))
                return httpx.Response(200, json=value)
            self.nodes[name] = Cluster(config, Journal(config.root),
                client=httpx.AsyncClient(transport=httpx.MockTransport(handle)), clock=lambda: self.now)
        self.connect([list(self.nodes)])

    def connect(self, groups):
        self.links = {(source, target) for group in groups for source in group for target in group if source != target}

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
    config = NodeConfig(node_id='node-a', host_name='node-a', root=tmp_path, workspace=tmp_path / 'workspace')
    node = Cluster(config, Journal(tmp_path))
    election = Election(network_id='default', members=['node-a'], candidate='node-a', term=5)
    try:
        assert node.vote(election)['granted']
        await node.close()
        node.journal.close()
        node = Cluster(config, Journal(tmp_path))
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


def test_local_configuration_rejects_credential_urls_and_traversal_ids():
    from pydantic import ValidationError
    for changes in [{'node_id': '../x'}, {'task_url': 'http://user:pass@localhost'}, {'peers': ['file:///tmp/x']}]:
        with pytest.raises(ValidationError):
            NodeConfig(**changes)
