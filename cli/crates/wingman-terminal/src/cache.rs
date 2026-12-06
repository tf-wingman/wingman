//! Small page caches evict distant reads while retaining the active page.

use std::collections::VecDeque;

pub struct PageCache<T> {
    maximum: usize,
    pages: VecDeque<(String, T)>,
}

impl<T> PageCache<T> {
    pub fn new(maximum: usize) -> Self {
        Self {
            maximum,
            pages: VecDeque::new(),
        }
    }

    pub fn insert(&mut self, key: String, page: T) {
        if let Some(index) = self.pages.iter().position(|(existing, _)| existing == &key) {
            self.pages.remove(index);
        }
        self.pages.push_front((key, page));
        self.pages.truncate(self.maximum);
    }

    pub fn get(&mut self, key: &str) -> Option<&T> {
        let index = self
            .pages
            .iter()
            .position(|(existing, _)| existing == key)?;
        let page = self.pages.remove(index)?;
        self.pages.push_front(page);
        self.pages.front().map(|(_, page)| page)
    }

    pub fn clear(&mut self) {
        self.pages.clear();
    }
    pub fn len(&self) -> usize {
        self.pages.len()
    }
    pub fn is_empty(&self) -> bool {
        self.pages.is_empty()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn paging_never_grows_beyond_the_cache_budget() {
        let mut cache = PageCache::new(4);
        for index in 0..1000 {
            cache.insert(index.to_string(), index);
        }
        assert_eq!(cache.len(), 4);
        assert!(cache.get("0").is_none());
        assert_eq!(cache.get("996"), Some(&996));
        cache.insert("1000".into(), 1000);
        assert_eq!(cache.get("996"), Some(&996));
        assert!(cache.get("997").is_none());
    }
}
